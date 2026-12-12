"""P33-T1 — adoption is an epoch fact; the priming boundary replaces at ts.

Covers D111 (``AC-D111.1``–``.4``) and D121 (``AC-D121.1``–``.3``).

The fixtures are deliberately small and use the same duck-typed host as
``tests/test_d67_forming_candle.py``: no real socket, no real DB beyond the
conftest's temp ``DB_PATH``.
"""

from __future__ import annotations

import inspect
import logging
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt6.QtWidgets import QApplication

import config.paths as paths
from data.bar_aggregator import (
    BarAggregator,
    TIMEFRAME_SECONDS,
    UnknownTimeframeError,
)
from data.bar_cache import BarCache
from data.models import Bar
from services import chart_model
from ui import lwc_view as LV
from ibkr.market_data import TIMEFRAME_CONFIG
from services import volume_baseline as volume_baseline_module
from services.alarm_monitor import AlarmMonitor
from services.backfill_service import (
    MissingSpan,
    bar_period_seconds,
    floor_bar_budget,
    plan_requests,
)
from services.volume_baseline import (
    VolumeBaselineService,
    bucket_for_ts,
    minutes_for_timeframe,
)
from ui.main_window import MainWindow
from ui.ticker_session import TickerSession

_REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session", autouse=True)
def _qt_app():
    """Session ``QApplication`` created at test time (never at import)."""
    app = QApplication.instance()
    if app is None:
        app = QApplication(["pytest"])
    return app


# 2026-06-01 00:00 ET — Monday and month start (week + month bucket).
P = 1_780_286_400
RTH_OPEN = 1_780_320_600        # 2026-06-01 09:30 ET
TUE_1000 = 1_780_408_800        # 2026-06-02 10:00 ET
TUE_1001 = 1_780_408_860        # 2026-06-02 10:01 ET
WED_1200 = 1_780_502_400        # 2026-06-03 12:00 ET

CACHED = (7300.0, 7350.0, 7290.0, 7340.0, 1000.0)   # O H L C V


class _FakeRTManager:
    def __init__(self):
        self.subs = {}
        self.unsubscribed = []

    def subscribe(self, symbol, contract):
        req_id = 9000 + len(self.subs)
        self.subs[req_id] = symbol
        return req_id

    def unsubscribe(self, req_id):
        self.unsubscribed.append(req_id)
        self.subs.pop(req_id, None)


class _FakeSubManager:
    def subscribe(self, symbol, req_id, kind, reissue=None, rebind=None):
        return None

    def unsubscribe(self, req_id):
        return None


class _FakeMDManager:
    def __init__(self):
        self.requests: list[dict] = []
        self._next = 7000

    def req_historical_data(self, **kwargs):
        self.requests.append(kwargs)
        self._next += 1
        return self._next


def make_host():
    host = SimpleNamespace()
    host.rt_manager = _FakeRTManager()
    host.sub_manager = _FakeSubManager()
    host.md_manager = _FakeMDManager()
    host._req_to_session = {}
    host._register_req_id = lambda req_id, sess: host._req_to_session.__setitem__(req_id, sess)
    host._unregister_req_id = lambda req_id: host._req_to_session.pop(req_id, None)
    host._on_session_prime_complete = lambda sess: None
    host._on_session_wave_complete = lambda sess: None
    host._on_session_prime_timeout = lambda sess: None
    host._on_session_wave_timeout = lambda sess: None
    return host


def _new_session(symbol="SPY"):
    host = make_host()
    session = TickerSession(symbol, host)
    session._wave_contract = object()     # no live contract resolution
    return session, host


def _cached_row(timeframe="1 week", values=CACHED):
    return Bar("SPY", timeframe, P, *values)


def _five(bar):
    return (bar.open, bar.high, bar.low, bar.close, bar.volume)


def _adopted_session():
    session, host = _new_session()
    session._wall_now = lambda: WED_1200
    session._wave_extended_hours = False
    agg = session.aggregator_for("1 week")
    session.set_bars("1 week", [_cached_row()])
    return session, host, agg


# ── AC-D111.1: the same cached row at a chunk END is a no-op ────────────────


def test_t01_same_row_end_does_not_reseed_or_regress(monkeypatch):
    session, _host, agg = _adopted_session()
    req_id = session.ensure_rt_subscribed()

    # A live 5-second bar extends the adopted base: H7300/7450/7290/7440,
    # volume 1000 + 500 = 1500.
    session.on_realtime_bar(
        req_id, TUE_1000, 7310.0, 7450.0, 7295.0, 7440.0, 500.0)
    live = agg.current_bar()
    assert _five(live) == (7300.0, 7450.0, 7290.0, 7440.0, 1500.0)

    calls: list[tuple] = []
    real = BarAggregator.adopt_period_base

    def spy(self, bar, *, epoch=0, merge=False):
        calls.append((bar.ts, epoch, merge))
        return real(self, bar, epoch=epoch, merge=merge)

    monkeypatch.setattr(BarAggregator, "adopt_period_base", spy)

    # The chunk END re-reads the same cached current-period row.
    session.set_bars("1 week", [_cached_row()])

    after = agg.current_bar()
    assert _five(after) == (7300.0, 7450.0, 7290.0, 7440.0, 1500.0)
    assert calls == []          # adoption is never even invoked
    assert agg._last_pushed_ts == TUE_1000


# ── AC-D111.2: a different row merges monotonically over live state ─────────


def test_t02_different_row_merges_monotonically():
    session, _host, agg = _adopted_session()
    req_id = session.ensure_rt_subscribed()

    session.on_realtime_bar(
        req_id, TUE_1000, 7310.0, 7450.0, 7295.0, 7440.0, 500.0)
    session.on_realtime_bar(
        req_id, TUE_1001, 7440.0, 7460.0, 7430.0, 7455.0, 300.0)
    live = agg.current_bar()
    live_high, live_low, live_volume = live.high, live.low, live.volume
    assert (live_high, live_low, live_volume) == (7460.0, 7290.0, 1800.0)

    refreshed = Bar("SPY", "1 week", P,
                    7310.0, 7390.0, 7280.0, 7360.0, 1200.0)
    session.set_bars("1 week", [refreshed])

    merged = agg.current_bar()
    # Independent merge computation, never a re-read of the aggregator.
    assert merged.open == refreshed.open == 7310.0
    assert merged.high == max(refreshed.high, live_high) == 7460.0
    assert merged.low == min(refreshed.low, live_low) == 7280.0
    assert merged.close == refreshed.close == 7360.0
    assert merged.volume == max(refreshed.volume, live_volume) == 1800.0
    assert agg.refresh_this_load is True
    assert agg._last_pushed_ts == TUE_1001


# ── AC-D111.3: an unrefreshed base is partial; a refreshed row clears it ────


def test_t03_partial_follows_the_refresh_this_load_clause():
    session, _host = _new_session()
    session._wall_now = lambda: WED_1200
    session._wave_extended_hours = False
    session.prepare_load("1 week")        # opens the load's adoption epoch
    agg = session.aggregator_for("1 week")
    session.set_bars("1 week", [_cached_row()])
    assert agg.has_period_base is True
    assert agg.refresh_this_load is False

    req_id = session.ensure_rt_subscribed()
    session.on_realtime_bar(
        req_id, TUE_1000, 7310.0, 7450.0, 7295.0, 7440.0, 500.0)
    forming = session.get_bars("1 week")[-1]
    assert forming.ts == P
    assert forming.partial is True        # unrefreshed base: not a claim

    # The wave completes with a refreshed current-period row covering the head.
    refreshed = Bar("SPY", "1 week", P,
                    7315.0, 7470.0, 7290.0, 7455.0, 1900.0)
    session.set_bars("1 week", [refreshed])
    assert agg.refresh_this_load is True

    session.on_realtime_bar(
        req_id, TUE_1001, 7455.0, 7465.0, 7445.0, 7460.0, 100.0)
    completed = session.get_bars("1 week")[-1]
    assert completed.ts == P
    assert completed.partial is False


# ── AC-D111.4: five chunk ENDs during one live merge are idempotent ─────────


def test_t04_five_ends_are_idempotent():
    session, _host, agg = _adopted_session()
    req_id = session.ensure_rt_subscribed()

    # A live bar extends the adopted base once; the same-ts redelivery (the
    # D121 replace) then makes the open bucket's value stable at that bar.
    session.on_realtime_bar(
        req_id, TUE_1000, 7310.0, 7450.0, 7295.0, 7440.0, 500.0)
    session.on_realtime_bar(
        req_id, TUE_1000, 7310.0, 7450.0, 7295.0, 7440.0, 500.0)
    first_live = _five(agg.current_bar())
    assert first_live == (7310.0, 7450.0, 7295.0, 7440.0, 500.0)

    snapshots = []
    for index in range(5):
        session.set_bars("1 week", [_cached_row()])
        snapshots.append(_five(agg.current_bar()))
        if index < 4:
            # Interleaved live pushes (the same-ts redelivery) must not move
            # the candle either; the next END's snapshot still matches.
            session.on_realtime_bar(
                req_id, TUE_1000, 7310.0, 7450.0, 7295.0, 7440.0, 500.0)

    assert snapshots == [first_live] * 5
    assert agg._last_pushed_ts == TUE_1000


# ── AC-D121.1: same-ts completed bar replaces; redelivery is idempotent ─────


def test_t05_same_ts_replaces_and_redelivery_is_idempotent():
    rows: dict[int, Bar] = {}

    def collect(bar, is_new):
        rows[int(bar.ts)] = bar

    agg = BarAggregator("SPY", "1 min", on_bar_update=collect)
    # A primed partial row (the still-forming minute).
    agg.push(60, 100.0, 101.0, 99.5, 100.5, 10.0)
    assert (agg.current_bar().high, agg.current_bar().close,
            agg.current_bar().volume) == (101.0, 100.5, 10.0)

    # The completed bar at the same ts: replace, never sum.
    agg.push(60, 102.0, 103.0, 101.0, 102.5, 25.0)
    assert agg._last_pushed_ts == 60
    assert (agg.current_bar().high, agg.current_bar().close,
            agg.current_bar().volume) == (103.0, 102.5, 25.0)

    # Redelivery of the same completed bar: still exactly one row.
    agg.push(60, 102.0, 103.0, 101.0, 102.5, 25.0)
    assert agg._last_pushed_ts == 60
    assert len(rows) == 1
    assert (rows[60].high, rows[60].close, rows[60].volume) == (
        103.0, 102.5, 25.0)
    assert (agg.current_bar().high, agg.current_bar().close,
            agg.current_bar().volume) == (103.0, 102.5, 25.0)


# ── AC-D121.2: the primed volume is replaced, not summed ────────────────────


def test_t06_prime_minute_volume_is_replaced_not_summed():
    agg = BarAggregator("SPY", "1 min")
    # The primed minute's volume already covers the first live 5-second span.
    agg.push(60, 100.0, 101.0, 99.0, 100.5, 100.0)
    # The live bar at the minute's own ts is its own aggregate.
    agg.push(60, 100.5, 102.0, 100.0, 101.5, 20.0)

    minute = agg.current_bar()
    assert minute.ts == 60
    assert minute.volume == 20.0          # never 100.0 + 20.0
    assert minute.open == 100.5
    assert minute.high == 102.0
    assert minute.low == 100.0
    assert minute.close == 101.5


# ── AC-D121.3: the tick path is untouched (source shape) ────────────────────


def test_t07_tick_path_and_ts_upsert_source_shape_is_unchanged():
    push_source = inspect.getsource(BarAggregator.push)
    assert "if self._last_pushed_ts is not None and ts < self._last_pushed_ts:" in push_source
    assert "ts <= self._last_pushed_ts" not in push_source

    tick_source = inspect.getsource(BarAggregator.push_tick)
    assert "def push_tick(self, trade_ts: int," in tick_source
    assert "self._last_bar_span_end" in tick_source
    assert "self._last_tick_ts" in tick_source
    assert "self._state.high = max(self._state.high, price)" in tick_source

    append_source = inspect.getsource(TickerSession._append_bar)
    assert "bisect.bisect_left" in append_source
    assert "series[i] = bar" in append_source


# ── P33-T2 / AC-D115.1, .2, .3, .5: canonical 1-min keys ──────────────────


def _monitor_session(symbol: str = "P33MON"):
    """A TickerSession plus a host the headless monitor accepts."""
    host = make_host()
    host._sessions = {}
    host.alarm_monitor = None
    host.status_bar = SimpleNamespace(
        showMessage=lambda *a, **k: None)
    session = TickerSession(symbol, host)
    session._wave_contract = object()
    host._sessions[symbol] = session
    return session, host


def test_t08_monitor_uses_canonical_one_minute_keys(monkeypatch):
    """P33-T2-01 / AC-D115.1: a headless session's aggregator, its
    ``BarCache`` seed query and its baseline divisor all use ``"1 min"``,
    and no production module keeps the short form as a key."""
    symbol = "P33MON"
    session, host = _monitor_session(symbol)
    BarCache.save_bars([
        Bar(symbol, "1 min", RTH_OPEN, 100.0, 101.0, 99.0, 100.5, 10.0),
    ])

    queried: list[str] = []
    real_get = BarCache.get_bars

    def spy_get(symbol_, timeframe, ext_hours=True):
        queried.append(timeframe)
        return real_get(symbol_, timeframe, ext_hours=ext_hours)

    monkeypatch.setattr(BarCache, "get_bars", staticmethod(spy_get))

    AlarmMonitor(host)._start_monitoring(session)

    assert list(session._aggregators) == ["1 min"]
    assert queried == ["1 min"]

    divisors: list[str] = []
    real_minutes = minutes_for_timeframe

    def spy_minutes(timeframe):
        divisors.append(timeframe)
        return real_minutes(timeframe)

    monkeypatch.setattr(
        volume_baseline_module, "minutes_for_timeframe", spy_minutes)
    VolumeBaselineService().record(
        symbol, RTH_OPEN, next(iter(session._aggregators)), 600.0)
    assert divisors == ["1 min"]

    for root in ("services", "ui", "data", "ibkr", "config"):
        for path in sorted((_REPO / root).rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            assert '"1m"' not in text, path
            assert "'1m'" not in text, path
    main_text = (_REPO / "main.py").read_text(encoding="utf-8")
    assert '"1m"' not in main_text
    assert "'1m'" not in main_text


def test_t09_unknown_timeframe_raises_named_error():
    """P33-T2-02 / AC-D115.2: a bogus key raises ``UnknownTimeframeError``
    (a ``ValueError``) at the aggregator, ``aggregator_for`` and the
    baseline divisor — never 300 s, never 1.0; canonical keys still work."""
    assert issubclass(UnknownTimeframeError, ValueError)

    with pytest.raises(UnknownTimeframeError):
        BarAggregator("SPY", "bogus")

    with pytest.raises(UnknownTimeframeError):
        minutes_for_timeframe("bogus")

    session, _host = _new_session()
    with pytest.raises(UnknownTimeframeError):
        session.aggregator_for("bogus")

    agg = BarAggregator("SPY", "5 mins")
    assert agg._period_seconds == TIMEFRAME_SECONDS["5 mins"]
    assert session.aggregator_for("1 min").timeframe == "1 min"
    assert minutes_for_timeframe("1 min") == 1.0
    assert minutes_for_timeframe("5 mins") == 5.0
    assert minutes_for_timeframe("1 hour") == 60.0


def test_t10_baseline_samples_are_per_minute_for_each_timeframe():
    """P33-T2-03 / AC-D115.3: 60 s / 300 s / 3600 s completed bars carrying
    the same volume V record exactly V, V/5 and V/60 samples."""
    svc = VolumeBaselineService()
    key = "P33VOL"
    volume = 300.0
    svc.record(key, RTH_OPEN, "1 min", volume)
    svc.record(key, RTH_OPEN, "5 mins", volume)
    svc.record(key, RTH_OPEN, "1 hour", volume)

    samples = list(svc._samples[(key, bucket_for_ts(RTH_OPEN))])
    assert samples == pytest.approx([volume, volume / 5.0, volume / 60.0])


def test_t11_monitor_seeds_from_canonical_cache_and_no_short_form_remains():
    """P33-T2-04 / AC-D115.5: a saved ``"1 min"`` bar seeds
    ``last_chart_price`` at monitoring start, and the four re-baselined
    suites no longer pin the short form."""
    symbol = "P33SEED"
    session, host = _monitor_session(symbol)
    close = 123.25
    BarCache.save_bars([
        Bar(symbol, "1 min", RTH_OPEN, 122.0, 124.0, 121.0, close, 50.0),
    ])

    AlarmMonitor(host)._start_monitoring(session)

    assert session.last_chart_price == pytest.approx(close)
    assert "1 min" in session._aggregators

    for rel in (
        "tests/test_d25_alarm_monitor.py",
        "tests/test_d98_outage_baseline.py",
        "tests/test_p9_alarm_persistence.py",
        "tests/test_d40_tws_lifecycle.py",
    ):
        text = (_REPO / rel).read_text(encoding="utf-8")
        assert '"1m"' not in text, rel
        assert "'1m'" not in text, rel


# ── P33-T4 / D118: span-derived durations, coverage unioned (AC-D118.1–.5) ──

P33_TIMEFRAMES = [
    "1 min",
    "5 mins",
    "15 mins",
    "30 mins",
    "1 hour",
    "4 hours",
    "1 day",
    "1 week",
    "1 month",
]

_D118_BASE = 1_780_286_400  # 2026-06-01 00:00 ET
_D118_SPANS = (900, 3600, 86_400, 10 * 86_400, 400 * 86_400)


def _duration_seconds(duration: str) -> int:
    """Parse an IBKR duration string exactly as the planner emits it."""
    magnitude, unit = duration.split()
    return int(magnitude) * {"S": 1, "D": 86_400, "Y": 365 * 86_400}[unit]


def _plan_anchor(plan) -> int:
    return int(
        datetime.strptime(plan.endDateTime, "%Y%m%d-%H:%M:%S")
        .replace(tzinfo=timezone.utc)
        .timestamp()
    )


def _plan_interval(plan) -> tuple[int, int]:
    """A plan's requested interval ``[anchor - duration, anchor]``."""
    anchor = _plan_anchor(plan)
    return anchor - _duration_seconds(plan.duration), anchor


def _merge_intervals(intervals) -> list[list[int]]:
    merged: list[list[int]] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def _covers(intervals, start: int, end: int) -> bool:
    return any(s <= start and end <= e for s, e in _merge_intervals(intervals))


def test_p33_t4_01_fifteen_minute_hole_buys_minutes_not_thirty_days():
    """P33-T4-01 / AC-D118.1: a 15-minute hole on ``1 min`` buys a narrow
    duration — its covered interval is >= 15 min and < 1 day — never ``30 D``.
    """
    start = RTH_OPEN
    end = start + 15 * 60
    plans = plan_requests([MissingSpan(start, end)], "1 min")

    assert 1 <= len(plans) <= 2
    intervals = [_plan_interval(p) for p in plans]
    covered = _merge_intervals(intervals)
    covered_start = min(s for s, _ in covered)
    covered_end = max(e for _, e in covered)
    assert covered_start <= start and covered_end >= end       # hole covered
    assert covered_end - covered_start >= 15 * 60              # >= the hole
    assert covered_end - covered_start < 86_400                # < one day

    configured = _duration_seconds(TIMEFRAME_CONFIG["1 min"]["duration"])
    period = bar_period_seconds("1 min")
    for plan in plans:
        assert plan.bar_size == TIMEFRAME_CONFIG["1 min"]["bar_size"]
        assert plan.duration != "30 D"
        assert period <= _duration_seconds(plan.duration) <= configured


def test_p33_t4_02_two_spans_ten_days_apart_do_not_overlap():
    """P33-T4-02 / AC-D118.2: two 1-day spans ten days apart request their own
    coverage — no two plans overlap and the union stays ~11 days, not ~40.
    """
    first_start = RTH_OPEN
    first_end = first_start + 86_400
    second_start = first_start + 10 * 86_400
    second_end = second_start + 86_400

    plans = plan_requests(
        [MissingSpan(first_start, first_end), MissingSpan(second_start, second_end)],
        "5 mins",
    )
    intervals = sorted(_plan_interval(p) for p in plans)

    # No two plans cover the same interval.
    for (_, prev_end), (next_start, _) in zip(intervals, intervals[1:]):
        assert prev_end <= next_start

    merged = _merge_intervals(intervals)
    total = sum(end - start for start, end in merged)
    assert total <= 11 * 86_400 + 300      # the spans' hull + one bar period
    assert total >= 2 * 86_400             # both 1-day spans are covered
    assert _covers(intervals, first_start, first_end)
    assert _covers(intervals, second_start, second_end)

    configured = _duration_seconds(TIMEFRAME_CONFIG["5 mins"]["duration"])
    for plan in plans:
        assert _duration_seconds(plan.duration) <= configured


def test_p33_t4_03_identity_dedup_survives_the_new_durations():
    """P33-T4-03 / AC-D118.3: identical or touching spans collapse to exactly
    one plan per ``(endDateTime, duration, bar_size)`` identity."""
    start = RTH_OPEN
    end = start + 3600

    duplicate = plan_requests(
        [MissingSpan(start, end), MissingSpan(start, end)], "5 mins"
    )
    ids = [(p.endDateTime, p.duration, p.bar_size) for p in duplicate]
    assert len(duplicate) == 1
    assert len(ids) == len(set(ids)) == 1

    touching = plan_requests(
        [MissingSpan(start, start + 1800), MissingSpan(start + 1800, end)], "5 mins"
    )
    ids = [(p.endDateTime, p.duration, p.bar_size) for p in touching]
    assert len(touching) == 1
    assert len(ids) == len(set(ids)) == 1
    assert _plan_anchor(touching[0]) == end


@pytest.mark.parametrize("timeframe", P33_TIMEFRAMES)
def test_p33_t4_04_every_issued_pair_is_legal(timeframe: str):
    """P33-T4-04 / AC-D118.4: across every timeframe and a span matrix each
    issued ``(bar_size, duration)`` pair is ``N S`` (whole minutes) or
    ``N D`` / ``N Y``, at least one bar period and never above the configured
    duration."""
    cfg = TIMEFRAME_CONFIG[timeframe]
    configured = _duration_seconds(cfg["duration"])
    period = bar_period_seconds(timeframe)

    for span_seconds in _D118_SPANS:
        plans = plan_requests(
            [MissingSpan(_D118_BASE, _D118_BASE + span_seconds)], timeframe
        )
        assert plans, (timeframe, span_seconds)
        for plan in plans:
            assert plan.bar_size == cfg["bar_size"]
            assert re.fullmatch(r"\d+ (S|D|Y)", plan.duration), plan.duration
            seconds = _duration_seconds(plan.duration)
            assert period <= seconds <= configured, (timeframe, plan.duration)
            magnitude = int(plan.duration.split()[0])
            if plan.duration.endswith(" S"):
                assert magnitude % 60 == 0 and 60 <= magnitude <= 86_400
            else:
                assert magnitude >= 1


def test_p33_t4_05_plans_are_newest_first_in_the_unchanged_order():
    """P33-T4-05 / AC-D118.5: plans stay newest-first, so the 162 retry, the
    silence sweeper and the wave watchdog observe the same ordering contract.
    """
    base = RTH_OPEN
    older = (base, base + 3600)
    newer = (base + 3 * 86_400, base + 3 * 86_400 + 3600)
    plans = plan_requests([MissingSpan(*older), MissingSpan(*newer)], "5 mins")
    anchors = [_plan_anchor(p) for p in plans]
    assert anchors == sorted(anchors, reverse=True)
    assert anchors[0] == newer[1]
    assert anchors[-1] == older[1]
    ids = [(p.endDateTime, p.duration, p.bar_size) for p in plans]
    assert len(ids) == len(set(ids))

    # A single merged span's own chunks also descend newest-first.
    big = plan_requests([MissingSpan(base, base + 75 * 86_400)], "5 mins")
    big_anchors = [_plan_anchor(p) for p in big]
    assert big_anchors == sorted(big_anchors, reverse=True)


# ── P33-T5 / D120: a rolling-second ledger; the replay slices and resumes ──


class _FakeMonotonic:
    """A hand-driven clock for the rolling one-second send ledger."""

    def __init__(self, now: float = 0.0):
        self.now = float(now)

    def time(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_p33_t5_01_idle_time_no_longer_banks_a_permit():
    """P33-T5-01 / AC-D120.1: after ten idle seconds a 100-send request still
    reports a wait, and the sends are admitted in at least two slices, with no
    rolling one-second window carrying more than ``MAX_REQ_PER_SEC``.
    """
    from config import settings
    from ibkr.pacing import PacingManager

    pm = PacingManager()
    clock = _FakeMonotonic(10.0)          # ten idle seconds, empty ledger
    pm._now = clock.time
    cap = settings.MAX_REQ_PER_SEC

    # Idle time banks no permit: the whole 100-send batch cannot fit one
    # window, so the wait is positive even with nothing in the ledger.
    assert pm.generic_wait_for_batch(100) > 0.0
    assert pm.generic_wait_for_batch(cap) == 0.0

    send_stamps: list[float] = []
    slices = 0
    sent = 0
    while sent < 100:
        units = min(100 - sent, cap)
        wait = pm.generic_wait_for_batch(units)
        if wait > 0:
            clock.advance(wait)
        with pm.generic_batch(units):
            send_stamps.extend([clock.now] * units)
            sent += units
            slices += 1
        assert len(pm._generic_send_times) <= cap

    assert sent == 100
    assert slices >= 2, "idle time must not flatten the batch into one burst"

    # Every rolling one-second window over the admitted sends stays capped.
    for at in send_stamps:
        in_window = sum(1 for other in send_stamps if at <= other < at + 1.0)
        assert in_window <= cap


def test_p33_t5_02_retire_sends_consume_pacing_units(monkeypatch):
    """P33-T5-02 / AC-D120.2: replaying 100 generic subscriptions books one
    unit per reissue and one per retire send, and the passes never carry more
    than ``MAX_REQ_PER_SEC`` sends in a rolling second.
    """
    from config import settings
    from ibkr import subscription_manager as sub_mod
    from ibkr.pacing import PacingExceeded, PacingManager
    from ibkr.subscription_manager import OPTION_LEGS, SubscriptionManager

    class _Legs:
        """The fake client: one issued reqId + one cancel per entry."""

        def __init__(self):
            self._next = 20_000
            self.issued: list[int] = []
            self.cancelled: list[int] = []

        def req_mkt_data(self, *_args) -> int:
            req_id = self._next
            self._next += 1
            self.issued.append(req_id)
            return req_id

        def cancel_mkt_data(self, req_id) -> None:
            self.cancelled.append(int(req_id))

    pm = PacingManager()
    clock = _FakeMonotonic(0.0)
    pm._now = clock.time
    monkeypatch.setattr(sub_mod, "pacing_manager", pm)

    legs = _Legs()
    reg = SubscriptionManager()
    for index in range(100):
        reg.subscribe(
            f"OPT{index}", 10_000 + index, OPTION_LEGS,
            reissue=lambda: legs.req_mkt_data(),
            rebind=lambda _new: None,
        )
    reg.set_cancel_hook(OPTION_LEGS, legs.cancel_mkt_data)

    per_pass: list[int] = []
    passes = 0
    while True:
        try:
            reg.replay_all({OPTION_LEGS})
        except PacingExceeded:
            pass                          # the caller's serial-fenced deferral
        passes += 1
        per_pass.append(len(pm._generic_send_times))
        assert per_pass[-1] <= settings.MAX_REQ_PER_SEC
        clock.advance(1.0)
        if not reg._replay_pending:
            break
        assert passes <= 10, "the replay must make progress, not livelock"

    assert passes >= 2, "100 sends must be sliced, never one burst"
    assert len(legs.issued) == 100
    assert len(legs.cancelled) == 100
    # Ledger units == subscribes + retire/cancel sends.
    assert sum(per_pass) == len(legs.issued) + len(legs.cancelled)
    assert reg._replay_pending == []


# ── P33-T6 / D119: no prefetch without retention headroom (AC-D119.1–.3) ──


class _PrefetchWindow:
    """The prefetch settle path's three ``MainWindow`` methods on a plain
    attribute holder — no QWidget construction is needed for the trigger."""

    maybe_prefetch = MainWindow.maybe_prefetch
    maybe_issue_prefetch_wave = MainWindow.maybe_issue_prefetch_wave
    _on_viewport_settled = MainWindow._on_viewport_settled

    def __init__(self, symbol, timeframe, now_ts):
        self._current_symbol = symbol
        self._current_tf = timeframe
        self._now_ts = lambda: now_ts
        self.ext_hours_btn = SimpleNamespace(isChecked=lambda: False)
        self._sessions: dict[str, TickerSession] = {}
        self._last_prefetch_decision: dict = {}
        self.status_bar = SimpleNamespace(showMessage=lambda *a, **k: None)
        self.raised: list = []

    def _raise_backfill_indicator(self, session):
        self.raised.append(session)


def _floor_fixture(symbol, count):
    """Seed ``count`` consecutive 5-min RTH bars from 09:45 Monday.

    The oldest session's 09:30 edge is then a planner-visible older hole (a
    gap of more than 1.5 bar periods inside the window), so the *pre-gate*
    trigger fires for any count. Returns ``(oldest_ts, now_ts)``.
    """
    timeframe = "5 mins"
    start = RTH_OPEN + 3 * 300          # 09:45 ET, mid-session
    bars = [
        Bar(symbol, timeframe, start + index * 300,
            100.0, 101.0, 99.0, 100.5, 10.0)
        for index in range(count)
    ]
    BarCache.save_bars(bars, ext_hours=False)
    return start, start + (count - 1) * 300 + 300


def test_p33_t6_01_no_prefetch_at_the_retention_floor():
    """P33-T6-01 / AC-D119.1: a cache at exactly ``floor_bar_budget`` fires
    no prefetch and issues no historical request; one bar under the floor the
    same planner-visible older hole still fires, proving the fixture."""
    timeframe = "5 mins"
    floor = floor_bar_budget(timeframe, False)

    symbol = "P33D119F"
    oldest, now = _floor_fixture(symbol, floor)
    session, host = _new_session(symbol)
    session._wave_contract = object()
    win = _PrefetchWindow(symbol, timeframe, now)
    win._sessions[symbol] = session

    win._on_viewport_settled(oldest, False)
    assert win._last_prefetch_decision["fire"] is False
    assert host.md_manager.requests == []

    # Control: the identical fixture one bar under the floor fires and issues.
    ctrl_symbol = "P33D119C"
    ctrl_oldest, ctrl_now = _floor_fixture(ctrl_symbol, floor - 1)
    ctrl_session, ctrl_host = _new_session(ctrl_symbol)
    ctrl_session._wave_contract = object()
    ctrl_win = _PrefetchWindow(ctrl_symbol, timeframe, ctrl_now)
    ctrl_win._sessions[ctrl_symbol] = ctrl_session

    ctrl_win._on_viewport_settled(ctrl_oldest, False)
    assert ctrl_win._last_prefetch_decision["fire"] is True
    assert len(ctrl_host.md_manager.requests) == 1


def test_p33_t6_02_three_settles_at_the_floor_issue_nothing():
    """P33-T6-02 / AC-D119.2: three consecutive settles at the oldest edge
    with no headroom issue no request and arm no wave machinery."""
    timeframe = "5 mins"
    floor = floor_bar_budget(timeframe, False)
    symbol = "P33D119S"
    oldest, now = _floor_fixture(symbol, floor)
    session, host = _new_session(symbol)
    session._wave_contract = object()
    win = _PrefetchWindow(symbol, timeframe, now)
    win._sessions[symbol] = session

    fires = []
    for _ in range(3):
        win._on_viewport_settled(oldest, False)
        fires.append(win._last_prefetch_decision["fire"])

    assert fires == [False, False, False]
    assert host.md_manager.requests == []
    assert session._history_req_ids == set()
    assert session._wave_plan_queue == []
    assert session._history_wave_timer.isActive() is False
    assert session._wave_continue_timer.isActive() is False
    assert session._silence_timer.isActive() is False


# ── P33-T6 / D128: reqId routing returns to baseline (AC-D128.1–.3) ──


class _CancelMD(_FakeMDManager):
    """A fake md manager that records the capability-guarded cancels."""

    def __init__(self):
        super().__init__()
        self.cancels: list[int] = []

    def cancel_historical_data(self, req_id):
        self.cancels.append(int(req_id))


class _TimeoutWindow:
    """The host surface ``_on_session_prime_timeout`` touches."""

    _on_session_prime_timeout = MainWindow._on_session_prime_timeout

    def __init__(self):
        self.completions: list = []

    def _on_session_prime_complete(self, session):
        self.completions.append(session)


def test_p33_t6_04_reqid_routing_returns_to_baseline():
    """P33-T6-04 / AC-D128.1: three completed waves and two prime timeouts
    leave ``_req_to_session`` at its pre-load size."""
    session, host = _new_session("P33D128")
    session._wall_now = lambda: WED_1200
    session._wave_extended_hours = False
    session.aggregator_for("5 mins")
    contract = object()
    baseline = len(host._req_to_session)
    win = _TimeoutWindow()

    for index in range(3):
        span = MissingSpan(WED_1200 - 3600 * (index + 1),
                           WED_1200 - 3600 * index)
        session.queue_wave_plans(
            plan_requests([span], "5 mins")[:1], contract, "5 mins", False)
        assert len(session._history_req_ids) == 1
        assert len(host._req_to_session) == baseline + 1
        for req_id in list(session._history_req_ids):
            session.on_historical_data_end(req_id)
        assert session._history_req_ids == set()
        assert len(host._req_to_session) == baseline

    for _ in range(2):
        assert session.prime_aggregator(
            contract, "5 mins", WED_1200 + 200, False) is True
        assert len(host._req_to_session) == baseline + 1
        MainWindow._on_session_prime_timeout(win, session)
        assert session._prime_req_id is None
        assert len(host._req_to_session) == baseline

    assert len(win.completions) == 2
    assert len(host._req_to_session) == baseline


def test_p33_t6_05_prime_timeout_and_supersede_cancel_once():
    """P33-T6-05 / AC-D128.2: a timed-out prime and a superseded prime each
    issue exactly one cancel for their reqId, drop the routing entry, and a
    client without the cancel method is tolerated."""
    # (a) The timeout backstop.
    session, host = _new_session("P33D128T")
    md = _CancelMD()
    host.md_manager = md
    session.aggregator_for("5 mins")
    assert session.prime_aggregator(
        object(), "5 mins", WED_1200 + 200, False) is True
    req_id = session._prime_req_id
    assert req_id in host._req_to_session

    win = _TimeoutWindow()
    MainWindow._on_session_prime_timeout(win, session)

    assert md.cancels == [req_id]
    assert session._prime_req_id is None
    assert req_id not in host._req_to_session

    # (b) A new load supersedes an issued prime.
    session2, host2 = _new_session("P33D128S")
    md2 = _CancelMD()
    host2.md_manager = md2
    session2.aggregator_for("5 mins")
    assert session2.prime_aggregator(
        object(), "5 mins", WED_1200 + 200, False) is True
    req2 = session2._prime_req_id

    session2.prepare_load("5 mins")

    assert md2.cancels == [req2]
    assert session2._prime_req_id is None
    assert req2 not in host2._req_to_session

    # (c) Capability guard: no ``cancel_historical_data`` on the client.
    session3, host3 = _new_session("P33D128G")
    assert not hasattr(host3.md_manager, "cancel_historical_data")
    session3.aggregator_for("5 mins")
    assert session3.prime_aggregator(
        object(), "5 mins", WED_1200 + 200, False) is True
    req3 = session3._prime_req_id

    session3.prepare_load("5 mins")

    assert session3._prime_req_id is None
    assert req3 not in host3._req_to_session


def test_p33_t6_06_late_events_for_a_removed_reqid_are_ignored(monkeypatch):
    """P33-T6-06 / AC-D128.3: a late bar/error/end for a cancelled prime's
    reqId writes no cache row and moves no wave state."""
    session, host = _new_session("P33D128L")
    host.md_manager = _CancelMD()
    session._wall_now = lambda: WED_1200
    session._wave_extended_hours = False
    session.aggregator_for("5 mins")
    assert session.prime_aggregator(
        object(), "5 mins", WED_1200 + 200, False) is True
    req_id = session._prime_req_id

    win = _TimeoutWindow()
    MainWindow._on_session_prime_timeout(win, session)
    assert len(win.completions) == 1

    saves: list = []
    real_save = BarCache.save_bars
    monkeypatch.setattr(
        BarCache, "save_bars",
        staticmethod(lambda bars, ext_hours=True: saves.append(list(bars))),
    )
    try:
        late = SimpleNamespace(
            date=str(WED_1200 + 60), open=1.0, high=2.0,
            low=0.5, close=1.5, volume=10.0,
        )
        session.on_historical_bar(req_id, late)
        session.on_historical_error(req_id, 162, "pacing violation")
        session.on_historical_data_end(req_id)
    finally:
        monkeypatch.setattr(BarCache, "save_bars", staticmethod(real_save))

    assert saves == []
    assert session._prime_req_id is None
    assert session._history_req_ids == set()
    assert session._wave_plan_queue == []
    assert session._pending_bars == []
    assert len(win.completions) == 1, "no extra attach / wave move"



# ── P33-T3 / D115.4: the one-shot, logged, idempotent learned-cache purge ──

_PURGE_KEY = "volume_baseline_purge_v1"

_VOLUME_BASELINE_DDL = """
CREATE TABLE volume_baseline (
    resolved_contract TEXT NOT NULL,
    bucket INTEGER NOT NULL,
    median REAL NOT NULL DEFAULT 0,
    mad REAL NOT NULL DEFAULT 0,
    n INTEGER NOT NULL DEFAULT 0,
    samples TEXT NOT NULL DEFAULT '[]',
    updated_at INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (resolved_contract, bucket)
);
"""

_PURGE_ROWS = [
    ("ESZ6", 570, 12.5, 1.5, 30, "[10, 12, 14, 12.5]", 1_780_000_000),
    ("ESZ6", 571, 40.0, 3.0, 30, "[38, 40, 42, 40]", 1_780_000_060),
    ("NQZ6", 570, 7.5, 0.5, 30, "[7, 8, 7.5, 8]", 1_780_000_000),
    ("NQZ6", 571, 9.0, 1.0, 30, "[8, 9, 10, 9]", 1_780_000_060),
]


def _seed_contaminated_db(path):
    """Write a pre-purge database holding several volume_baseline rows."""
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(_VOLUME_BASELINE_DDL)
        conn.executemany(
            "INSERT INTO volume_baseline (resolved_contract, bucket, median,"
            " mad, n, samples, updated_at) VALUES (?,?,?,?,?,?,?)",
            _PURGE_ROWS,
        )
        conn.commit()
    finally:
        conn.close()


def _purge_records(caplog):
    return [
        rec for rec in caplog.records
        if "volume_baseline row(s)" in rec.getMessage()
    ]


def _baseline_rows(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM volume_baseline").fetchone()[0]


def _purge_marker(conn):
    return conn.execute(
        "SELECT value FROM app_meta WHERE key = ?", (_PURGE_KEY,)
    ).fetchone()


def test_p33_t3_01_first_open_purges_once_and_logs_once(
        tmp_path, monkeypatch, caplog):
    """P33-T3-01 / AC-D115.4: opening a contaminated DB deletes every
    ``volume_baseline`` row, writes ``app_meta['volume_baseline_purge_v1']``
    and emits exactly one INFO record naming the count and the reason; a
    second open deletes nothing and logs nothing."""
    from data.db import DB          # module import (and its singleton) first

    db_file = tmp_path / "p33_purge_once.sqlite3"
    _seed_contaminated_db(db_file)
    monkeypatch.setattr(paths, "_DB_FILENAME", str(db_file))

    with caplog.at_level(logging.INFO):
        first = DB()
    try:
        assert _baseline_rows(first.conn) == 0
        marker = _purge_marker(first.conn)
        assert marker is not None, "the purge must write its marker"
        record = _purge_records(caplog)
        assert len(record) == 1, [r.getMessage() for r in caplog.records]
        message = record[0].getMessage()
        assert str(len(_PURGE_ROWS)) in message, message
        assert "contaminated" in message.lower(), message
        assert "volume_baseline" in message
        # ISO-8601, close enough to now to be this purge's own timestamp.
        parsed = datetime.fromisoformat(marker[0])
        now = datetime.now(timezone.utc)
        assert abs((now - parsed).total_seconds()) < 300.0
    finally:
        first.conn.close()

    caplog.clear()
    with caplog.at_level(logging.INFO):
        second = DB()
    try:
        assert _baseline_rows(second.conn) == 0
        assert _purge_marker(second.conn) == marker, (
            "the marker value must not move")
        assert _purge_records(caplog) == [], "a second open must not log"
    finally:
        second.conn.close()


def test_p33_t3_02_purge_is_marker_guarded_and_never_recomputes(
        tmp_path, monkeypatch):
    """P33-T3-02 / AC-D115.4: the marker is the purge's timestamp; the table
    stays empty across opens (nothing recomputed or back-filled); a row added
    afterwards -- the ``record``/``prime_from_bars`` path -- survives a third
    open; and the purge is reachable only from the DB-open migration."""
    from data.db import DB

    db_file = tmp_path / "p33_purge_idempotent.sqlite3"
    _seed_contaminated_db(db_file)
    monkeypatch.setattr(paths, "_DB_FILENAME", str(db_file))

    first = DB()
    try:
        assert _baseline_rows(first.conn) == 0
        marker = _purge_marker(first.conn)
        assert marker is not None
        # The marker's value is a parseable ISO-8601 timestamp.
        assert datetime.fromisoformat(marker[0])
    finally:
        first.conn.close()

    # No recompute / back-fill: the table is still empty on the next open.
    second = DB()
    try:
        assert _baseline_rows(second.conn) == 0
        assert _purge_marker(second.conn) == marker
    finally:
        second.conn.close()

    # A real-bar recording after the purge is data, not contamination: the
    # next open must leave it alone (the marker is present).
    recorded = sqlite3.connect(str(db_file))
    try:
        recorded.execute(
            "INSERT INTO volume_baseline (resolved_contract, bucket, median,"
            " mad, n, samples, updated_at) VALUES (?,?,?,?,?,?,?)",
            ("ESZ6", 570, 55.0, 2.0, 30, "[55, 55, 55]", 1_780_000_120),
        )
        recorded.commit()
    finally:
        recorded.close()

    third = DB()
    try:
        assert _baseline_rows(third.conn) == 1, "the third open must delete nothing"
        surviving = third.conn.execute(
            "SELECT resolved_contract, bucket FROM volume_baseline"
        ).fetchall()
        assert surviving == [("ESZ6", 570)]
    finally:
        third.conn.close()

    # Reachability: the purge lives in _migrate_schema, and nothing outside
    # data/db.py reaches that migration -- no bar path can reach the purge.
    db_source = (_REPO / "data" / "db.py").read_text(encoding="utf-8")
    assert "DELETE FROM volume_baseline" in inspect.getsource(DB._migrate_schema)
    assert db_source.count("DELETE FROM volume_baseline") == 1
    assert db_source.count(_PURGE_KEY) == 1
    callers = []
    for root in ("services", "ui", "data", "ibkr", "config"):
        for path in sorted((_REPO / root).rglob("*.py")):
            if path == _REPO / "data" / "db.py":
                continue
            if "_migrate_schema()" in path.read_text(encoding="utf-8"):
                callers.append(path.relative_to(_REPO).as_posix())
    assert callers == [], f"a non-DB module calls the migration: {callers}"


# ── P33-T7 / D113: the study render guard sees the forming bar's values ────

_D113_SYMBOL = "P33D113"
_D113_TF = "5 mins"
_D113_PERIOD = 300
_D113_FIRST_TS = RTH_OPEN              # 2026-06-01 09:30 ET, mid-session
_D113_COUNT = 30
_D113_FORMING_CLOSE = 129.5
_D113_TICK_CLOSE = 190.0

_D113_SMA5 = {"type": "sma", "enabled": True,
              "params": {"period": 5, "color": "#ffcc00"}}

#: SMA, EMA, Bollinger, RSI and MACD enabled together — one pass proves every
#: overlay/oscillator family follows the moved forming bar.
_D113_STUDIES = [
    {"type": "sma", "enabled": True, "params": {"period": 5}},
    {"type": "ema", "enabled": True, "params": {"period": 5}},
    {"type": "bollinger", "enabled": True,
     "params": {"period": 5, "std_dev": 2.0}},
    {"type": "rsi", "enabled": True, "params": {"period": 5}},
    {"type": "macd", "enabled": True,
     "params": {"fast": 3, "slow": 6, "signal": 3}},
]


def _d113_closes(forming_close: float = _D113_FORMING_CLOSE) -> list[float]:
    """30 closes; the four before the forming bar are 120/125/128/135.

    That makes the reviewer's fixture exact: SMA(5) = 127.5 before the tick
    (637.5 / 5) and 139.6 after the forming close moves to 190.0 (698 / 5).
    The steadier early closes keep RSI/EMA/MACD off their degenerate values,
    so every study's last point genuinely moves.
    """
    lead = [100.0 + (index % 7) * 0.5 + index * 0.1
            for index in range(_D113_COUNT - 5)]
    return lead + [120.0, 125.0, 128.0, 135.0, forming_close]


def _d113_bar(ts: int, prev_close: float, close: float,
              index: int) -> Bar:
    return Bar(
        symbol=_D113_SYMBOL, timeframe=_D113_TF, ts=ts,
        open=prev_close,
        high=max(prev_close, close) + 1.0,
        low=min(prev_close, close) - 1.0,
        close=close,
        volume=100.0 + index,
    )


def _d113_bars(last_close: float = _D113_FORMING_CLOSE) -> list[Bar]:
    """30 consecutive 5-min RTH bars; the last one is the forming bar."""
    closes = _d113_closes(last_close)
    bars = []
    for index, close in enumerate(closes):
        previous = closes[index - 1] if index else close - 0.5
        bars.append(_d113_bar(
            _D113_FIRST_TS + index * _D113_PERIOD, previous, close, index))
    return bars


def _d113_view(studies) -> LV.LwcChartView:
    view = LV.LwcChartView(tz_offset=14400)      # EDT
    view.set_symbol(_D113_SYMBOL)
    view.set_timeframe(_D113_TF)
    view.set_extended_hours(False)
    view.set_studies(studies)
    view.set_series("candles", _d113_bars())
    return view


def _d113_tick(close: float = _D113_TICK_CLOSE) -> Bar:
    ts = _D113_FIRST_TS + (_D113_COUNT - 1) * _D113_PERIOD
    previous = _d113_closes()[-2]
    return _d113_bar(ts, previous, close, _D113_COUNT - 1)


def _d113_expected(model, overlay_id):
    if overlay_id.endswith("_hist"):
        key = overlay_id[: -len("_hist")]
        return [None if (m is None or s is None) else m - s
                for m, s in zip(model[key], model[f"{key}_signal"])]
    return model[overlay_id]


def test_p33_t7_01_intra_bar_tick_recomputes_the_forming_sma():
    """P33-T7-01 / AC-D113.1: 30 bars, SMA(5), one intra-bar tick moving the
    forming close 129.5 → 190; the emitted study op's last value becomes the
    independently computed SMA (≈139.6), not the first-tick 127.5."""
    view = _d113_view([_D113_SMA5])
    assert view.study_overlays["sma:0"][-1] == pytest.approx(127.5)

    envelopes_before = len(view.study_envelopes)
    view.update_live_bar(_d113_tick())

    assert len(view.study_envelopes) == envelopes_before + 1
    emitted = view.study_envelopes[-1]["ops"]
    sma_op = next(op for op in emitted if op["kind"] == "sma:0")

    expected = sum(bar.close for bar in view.plotted_bars[-5:]) / 5.0
    assert expected == pytest.approx(139.6)
    assert sma_op["cols"]["value"][-1] == pytest.approx(expected)

    # The same value from a cold shared-model computation over these bars.
    model, _states = chart_model.compute_study_values(
        view.plotted_bars, [_D113_SMA5], chart_model.StudyCache(),
        _D113_SYMBOL, _D113_TF)
    assert sma_op["cols"]["value"][-1] == pytest.approx(model["sma:0"][-1])


def test_p33_t7_02_identical_state_emits_zero_study_ops():
    """P33-T7-02 / AC-D113.2: a render whose plotted values and study
    configuration are unchanged emits zero study ops on the channel."""
    view = _d113_view([_D113_SMA5])
    signature = view.study_overlay_signature()

    seen: list = []
    view.studyOpsEmitted.connect(seen.append)

    # Same configuration, re-applied.
    view.set_studies([dict(_D113_SMA5)])
    assert seen == []
    assert view.study_overlay_signature() == signature

    # Same bar count, same ts, same OHLCV — an update that moves nothing.
    last = view.plotted_bars[-1]
    unchanged = Bar(last.symbol, last.timeframe, last.ts, last.open,
                    last.high, last.low, last.close, last.volume)
    view.update_live_bar(unchanged)
    assert seen == []
    assert view.study_overlay_signature() == signature
    assert view.study_overlays["sma:0"][-1] == pytest.approx(127.5)


def test_p33_t7_03_every_enabled_study_follows_the_tick():
    """P33-T7-03 / AC-D113.3: SMA, EMA, Bollinger, RSI and MACD enabled; one
    move of the forming close changes every last point to its independently
    computed value in the same pass."""
    view = _d113_view(_D113_STUDIES)
    before = {kind: list(values) for kind, values in view.study_overlays.items()}
    assert before, "the fixture must render at least one study"

    envelopes_before = len(view.study_envelopes)
    view.update_live_bar(_d113_tick())

    assert len(view.study_envelopes) == envelopes_before + 1
    emitted = view.study_envelopes[-1]["ops"]
    assert emitted, "the moved forming bar must publish the study ops"

    model, _states = chart_model.compute_study_values(
        view.plotted_bars, _D113_STUDIES, chart_model.StudyCache(),
        _D113_SYMBOL, _D113_TF)

    seen_kinds = set()
    for op in emitted:
        kind = op["kind"]
        if op.get("op") != "set_study":
            continue
        seen_kinds.add(kind)
        expected = _d113_expected(model, kind)
        assert op["cols"]["value"][-1] == pytest.approx(expected[-1]), kind
        assert not (op["cols"]["value"][-1]
                    == pytest.approx(before[kind][-1])), kind

    assert seen_kinds == set(before), "every rendered study must be re-emitted"


#: Golden output of ``compute_study_values`` for the fixed input below — the
#: arithmetic is not part of D113 and must not move (AC-D113.4).
_D113_GOLDEN_BARS = [
    (100.0, 101.0, 99.0, 100.5, 10.0),
    (100.5, 102.0, 100.0, 101.5, 12.0),
    (101.5, 103.0, 101.0, 102.5, 14.0),
    (102.5, 104.0, 101.5, 103.0, 16.0),
    (103.0, 103.5, 100.5, 101.0, 18.0),
    (101.0, 101.5, 98.5, 99.0, 20.0),
    (99.0, 100.0, 98.0, 99.5, 22.0),
    (99.5, 102.5, 99.0, 102.0, 24.0),
]

_D113_GOLDEN_STUDIES = [
    {"type": "sma", "enabled": True, "params": {"period": 3}},
    {"type": "ema", "enabled": True, "params": {"period": 3}},
    {"type": "bollinger", "enabled": True,
     "params": {"period": 3, "std_dev": 2.0}},
    {"type": "rsi", "enabled": True, "params": {"period": 3}},
    {"type": "macd", "enabled": True,
     "params": {"fast": 2, "slow": 4, "signal": 2}},
]

_D113_GOLDEN = {
    "sma:0": [None, None, 101.5, 102.33333333333333, 102.16666666666667,
              101.0, 99.83333333333333, 100.16666666666667],
    "ema:1": [None, None, 101.5, 102.25, 101.625, 100.3125, 99.90625,
              100.953125],
    "bollinger:2": [None, None, 103.13299316185545, 103.58055246225797,
                    103.86633983786426, 104.2659863237109,
                    101.53300650453092, 102.79133595800394],
    "bollinger:2_mid": [None, None, 101.5, 102.33333333333333,
                        102.16666666666667, 101.0, 99.83333333333333,
                        100.16666666666667],
    "bollinger:2_lower": [None, None, 99.86700683814455, 101.08611420440869,
                          100.46699349546908, 97.7340136762891,
                          98.13366016213574, 97.5419973753294],
    "rsi:3": [None, None, None, 100.0, 41.935483870967744,
              22.413793103448285, 33.94495412844037, 68.76355748373102],
    "macd:4": [None, None, None, 0.7916666666666572, 0.03055555555553724,
               -0.6631481481481529, -0.49171604938271685,
               0.340361316872432],
    "macd:4_signal": [None, None, None, None, 0.4111111111110972,
                      -0.3050617283950695, -0.42949794238683436,
                      0.08374156378600986],
}


def test_p33_t7_04_compute_study_values_output_is_byte_identical():
    """P33-T7-04 / AC-D113.4: the fixed input's ``compute_study_values``
    output is exactly the golden arrays — D113 changed the render guard, not
    the arithmetic (the P31 tick suites ride the same test command)."""
    bars = [
        Bar(_D113_SYMBOL, _D113_TF, _D113_FIRST_TS + index * _D113_PERIOD,
            open_, high, low, close, volume)
        for index, (open_, high, low, close, volume)
        in enumerate(_D113_GOLDEN_BARS)
    ]
    all_vals, states = chart_model.compute_study_values(
        bars, _D113_GOLDEN_STUDIES, chart_model.StudyCache(),
        _D113_SYMBOL, _D113_TF)
    assert all_vals == _D113_GOLDEN
    assert sorted(states) == sorted(_D113_GOLDEN.keys() - {"macd:4_signal",
                                                          "bollinger:2_mid",
                                                          "bollinger:2_lower"})
