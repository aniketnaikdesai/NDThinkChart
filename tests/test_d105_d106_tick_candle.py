"""P31-01 / D105 + D106 — one candle per span, and the bar owns its span.

The evidence is unit-level and needs no socket: a ``TickerSession`` on the
duck-typed host shape ``tests/test_d67_forming_candle.py`` uses, its
``_wall_now`` replaced by a fake clock and ``_tick_req_id`` set to a known id
(the same seam the bar path's fixtures use for ``_rt_req_id``). Assertions are
structural — row identity, the running extremes, the two separate watermarks,
and the view's republish path — never visual.

AC map (the wave file's ``tests`` array):

* ``P31-T1-01`` — AC-D105.1: ticks refine one forming row before any bar.
* ``P31-T1-02`` — AC-D105.1: a repeated price with no new extreme emits
  nothing and changes no field.
* ``P31-T1-03`` — AC-D106.2: the bar wins ``close``; a later tick moves it
  again; a wider tick extreme survives the bar's narrower high.
* ``P31-T1-04`` — AC-D106.3: the first bar owns ``open``, volume is bar-only,
  ``open_from_tick`` is cleared once a bar set it.
* ``P31-T1-05`` — AC-D106.4: the bar lands after 30 ticks; a tick inside the
  bar-owned span is ignored; a tick at the span's end applies.
* ``P31-T1-06`` — AC-D106.4/AC-D106.3: the period-boundary fixture in both
  arrival orders produces the same ``12:00`` row (volume included).
* ``P31-T1-07`` — AC-D106.1: the view leg — an older row rides one ``set_bars``
  + one ``set_volume`` and *never* an older-ts ``update_bar`` (S-P31-8).
* ``P31-T1-08`` — AC-D105.3: ticks never evaluate alarms, move
  ``_last_chart_price``, mark the stream live or write SQLite.
* ``P31-T1-09`` — AC-D108.1: one tick advances every loaded timeframe; a
  foreign reqId moves neither.
* ``P31-T1-10`` — AC-D106.2/RC-10: the boundary republish recomputes heikin
  over the whole series and never calls ``_tick_candle_cols``.
* ``P31-T1-11`` — AC-D106.4: journey 88's edges (old buckets, cleared
  ``_closing``, an adopted week base, the prime leg).
* ``P31-T1-13`` — ESC-155: ``update_live_bar``'s docstring names the
  completed-row republish and never claims history is not resent.
"""

from __future__ import annotations

import inspect
from types import SimpleNamespace

import pytest
from PyQt6.QtWidgets import QApplication

from data.bar_aggregator import BarAggregator
from data.bar_cache import BarCache
from data.models import Alarm, Bar
from services import chart_model
from ui import lwc_bridge as LB
from ui.lwc_view import LwcChartView
from ui.ticker_session import TickerSession
from data.alarm_store import AlarmStore


@pytest.fixture(scope="session", autouse=True)
def _qt_app():
    """The session ``QApplication``, created at test time (see D67's suite)."""
    app = QApplication.instance()
    if app is None:
        app = QApplication(["pytest"])
    return app


# 2026-06-01 12:00 ET — a multiple of both 60 s and 900 s, so one instant is
# a bucket start for ``1 min`` and ``15 mins`` alike.
MON_1200 = 1_780_329_600
BASE = MON_1200
# The same Monday's week bucket start (2026-06-01 00:00 ET).
P = 1_780_286_400
NEXT_MON = 1_780_891_200        # 2026-06-08 00:00 ET
NEXT_MON_RTH = 1_780_925_400    # 2026-06-08 09:30 ET

TICK_REQ = 7
BAR_REQ = 11


# ── harness ────────────────────────────────────────────────────────────────


def _make_host():
    """Minimal duck-typed host — no MainWindow, no sockets."""
    host = SimpleNamespace()
    host._req_to_session = {}
    host._register_req_id = (
        lambda req_id, sess: host._req_to_session.__setitem__(req_id, sess))
    host._unregister_req_id = (
        lambda req_id: host._req_to_session.pop(req_id, None))
    return host


def _new_session(wall: int = MON_1200):
    host = _make_host()
    session = TickerSession("SPY", host)
    session._wave_contract = object()
    session._wall_now = lambda: wall
    session._tick_req_id = TICK_REQ
    return session, host


def _capture(session):
    """Collect ``(bar, is_new)`` from ``bar_updated``."""
    emitted = []
    session.bar_updated.connect(
        lambda bar, is_new: emitted.append((bar, is_new)))
    return emitted


def _row(session, timeframe="1 min"):
    rows = session.get_bars(timeframe)
    assert rows, f"no rows for {timeframe!r}"
    return rows[-1]


def _bar(ts, o=100.0, h=101.0, l=99.0, c=100.5, v=10.0, timeframe="1 min"):
    return Bar("SPY", timeframe, int(ts), open=o, high=h, low=l, close=c,
               volume=v)


def _hist(ts, o, h, l, c, v):
    """IBKR historical-bar stand-in (``parse_ibkr_date``: 10-digit epoch)."""
    return SimpleNamespace(date=str(ts), open=o, high=h, low=l, close=c,
                           volume=v)


def _make_view(timeframe="1 min"):
    view = LwcChartView()
    view.bridge.set_ready(True)
    view.set_timeframe(timeframe)
    return view


# ── P31-T1-01 / -02: ticks refine the forming row, a quiet tape emits none ──


def test_a_ticks_refine_one_forming_row():
    session, _host = _new_session()
    session.aggregator_for("1 min")
    emitted = _capture(session)

    prices = [100.0, 100.2, 99.8, 100.1, 99.9]
    running_hi = float("-inf")
    running_lo = float("inf")
    states = set()
    for i, price in enumerate(prices):
        running_hi = max(running_hi, price)
        running_lo = min(running_lo, price)
        session.on_tick_price(TICK_REQ, price, trade_ts=BASE + i)

        rows = session.get_bars("1 min")
        assert len(rows) == 1
        row = rows[-1]
        assert int(row.ts) == BASE
        assert row.close == price
        assert row.high == running_hi
        assert row.low == running_lo
        assert row.volume == 0.0
        assert row.open == prices[0]      # the tick that opened the bucket
        states.add((row.open, row.high, row.low, row.close))

    assert len(states) >= 3
    assert len(emitted) == len(prices)
    assert all(int(b.ts) != BASE + 5 for b in session.get_bars("1 min"))


def test_b_a_repeated_price_with_no_new_extreme_emits_nothing():
    session, _host = _new_session()
    session.aggregator_for("1 min")
    emitted = _capture(session)

    prices = [100.0, 100.2, 99.8, 100.1, 99.9]
    for i, price in enumerate(prices):
        session.on_tick_price(TICK_REQ, price, trade_ts=BASE + i)

    before = _row(session)
    before_fields = (before.ts, before.open, before.high, before.low,
                     before.close, before.volume)
    count = len(emitted)

    # Same close, neither a new high nor a new low: the candle did not move.
    session.on_tick_price(TICK_REQ, prices[-1], trade_ts=BASE + 5)

    assert len(emitted) == count
    after = _row(session)
    assert (after.ts, after.open, after.high, after.low, after.close,
            after.volume) == before_fields


# ── P31-T1-03 / -04: the bar owns its span ─────────────────────────────────


def test_c_bar_wins_close_and_a_later_tick_moves_it_again():
    session, _host = _new_session()
    session.aggregator_for("1 min")
    session._rt_req_id = BAR_REQ

    session.on_tick_price(TICK_REQ, 100.05, trade_ts=BASE)
    session.on_tick_price(TICK_REQ, 100.02, trade_ts=BASE + 1)
    assert _row(session).close == 100.02
    assert _row(session).high == 100.05

    session.on_realtime_bar(BAR_REQ, BASE, 100.02, 100.04, 100.00, 100.00, 10.0)
    row = _row(session)
    assert row.close == 100.00
    # The bar's narrower high does not cap the tick's wider extreme.
    assert row.high == 100.05
    assert row.volume == 10.0

    session.on_tick_price(TICK_REQ, 100.03, trade_ts=BASE + 5)
    row = _row(session)
    assert row.close == 100.03
    assert row.high == 100.05
    assert row.volume == 10.0


def test_d_first_bar_owns_open_and_volume_is_bar_only():
    session, _host = _new_session()
    agg = session.aggregator_for("1 min")
    session._rt_req_id = BAR_REQ

    session.on_tick_price(TICK_REQ, 100.5, trade_ts=BASE)
    assert agg._state.open_from_tick is True

    session.on_realtime_bar(BAR_REQ, BASE, 100.0, 100.8, 100.2, 100.6, 10.0)
    session.on_realtime_bar(BAR_REQ, BASE + 5, 100.2, 100.9, 99.9, 100.7, 15.0)

    row = _row(session)
    assert row.open == 100.0              # the first bar's open
    assert row.volume == 25.0             # the two bars' sum, ticks added zero
    assert agg._state.open_from_tick is False
    assert agg.current_bar().open == 100.0


# ── P31-T1-05: the bar lands after any number of ticks ─────────────────────


def test_e_bar_lands_after_ticks_and_bar_owned_span_is_ignored():
    session, _host = _new_session()
    agg = session.aggregator_for("1 min")
    session._rt_req_id = BAR_REQ
    emitted = _capture(session)

    for i in range(30):
        session.on_tick_price(TICK_REQ, 100.0 + i * 0.01, trade_ts=BASE)

    session.on_realtime_bar(BAR_REQ, BASE, 100.2, 100.4, 100.1, 100.25, 50.0)

    # The bar is applied, not treated as a stale replay.
    assert agg._last_pushed_ts == BASE
    bar_emissions = [
        bar for bar, is_new in emitted
        if int(bar.ts) == BASE and is_new is False]
    assert bar_emissions
    assert bar_emissions[-1].close == 100.25

    count = len(emitted)
    # A tick whose trade time is inside the bar-owned span is ignored.
    session.on_tick_price(TICK_REQ, 101.0, trade_ts=BASE + 2)
    assert len(emitted) == count
    assert _row(session).close == 100.25
    assert _row(session).high == 100.4

    # A tick at the span's end applies.
    session.on_tick_price(TICK_REQ, 101.0, trade_ts=BASE + 5)
    assert _row(session).close == 101.0
    assert _row(session).high == 101.0


# ── P31-T1-06 / -07: the period-boundary race, both orders, and the view ────


def _build_boundary(order: str):
    """Run the boundary fixture in ``order`` ('tick_first' or 'bar_first').

    Returns ``(session, emitted, corrected_1200, row_1201, rows_before_bar)``.
    """
    session, _host = _new_session(wall=BASE + 58)
    session.aggregator_for("1 min")
    session._rt_req_id = BAR_REQ

    # The 12:00 candle, built from bars whose last ts is 12:00:50.
    session.on_realtime_bar(BAR_REQ, BASE, 100.0, 101.0, 99.0, 100.5, 1000.0)
    session.on_realtime_bar(
        BAR_REQ, BASE + 50, 100.5, 102.0, 98.0, 101.0, 500.0)
    emitted = _capture(session)

    late_bar = (BAR_REQ, BASE + 55, 101.0, 103.0, 97.0, 101.5, 200.0)
    if order == "tick_first":
        session._wall_now = lambda: BASE + 60
        session.on_tick_price(TICK_REQ, 101.2)          # opens 12:01
        before_late = len(session.get_bars("1 min"))
        session.on_realtime_bar(*late_bar)              # completes 12:00
        after_late = len(session.get_bars("1 min"))
    else:
        before_late = len(session.get_bars("1 min"))
        session.on_realtime_bar(*late_bar)              # merges into 12:00
        after_late = len(session.get_bars("1 min"))
        session._wall_now = lambda: BASE + 60
        session.on_tick_price(TICK_REQ, 101.2)          # rolls to 12:01

    rows = session.get_bars("1 min")
    assert len(rows) == 2
    assert after_late == before_late        # the late bar corrects, never appends
    corrected = next(b for b in rows if int(b.ts) == BASE)
    forming = next(b for b in rows if int(b.ts) == BASE + 60)
    return session, emitted, corrected, forming, (before_late, after_late)


def test_e2_boundary_both_arrival_orders_produce_the_same_row():
    a_session, a_emitted, a_row, a_forming, _ = _build_boundary("tick_first")
    b_session, b_emitted, b_row, b_forming, _ = _build_boundary("bar_first")

    assert (a_row.ts, a_row.open, a_row.high, a_row.low, a_row.close,
            a_row.volume) == (
        BASE, 100.0, 103.0, 97.0, 101.5, 1700.0)
    assert (b_row.ts, b_row.open, b_row.high, b_row.low, b_row.close,
            b_row.volume) == (
        BASE, 100.0, 103.0, 97.0, 101.5, 1700.0)

    # The open 12:01 candle never took the closed bucket's volume.
    assert a_forming.ts == BASE + 60 and a_forming.volume == 0.0
    assert b_forming.ts == BASE + 60 and b_forming.volume == 0.0

    for emitted in (a_emitted, b_emitted):
        carried = [(bar, is_new) for bar, is_new in emitted
                   if int(bar.ts) == BASE and is_new is False]
        assert len(carried) == 1
        assert carried[0][0].volume == 1700.0


def test_e2_view_leg_republishes_the_series_not_an_older_update():
    session, _emitted, corrected, forming, _ = _build_boundary("tick_first")

    view = _make_view("1 min")
    old_1200 = _bar(BASE, o=100.0, h=102.0, l=98.0, c=101.0, v=1500.0)
    forming.partial = True                    # the marker must survive the replace
    view.set_series("candles", [old_1200, forming])
    view.bridge.flush()
    plotted_before = len(view._plotted)

    view.update_live_bar(corrected)
    env = view.bridge.flush()
    assert env is not None
    ops = env["ops"]

    set_bars = [op for op in ops
                if op.get("op") == "set_bars" and op.get("series") == "candles"]
    set_volume = [op for op in ops
                  if op.get("op") == "set_volume" and op.get("series") == "volume"]
    assert len(set_bars) == 1
    assert len(set_volume) == 1
    assert not any(op.get("op") == "update_bar" for op in ops)

    folded = {row[0]: row for row in LB.apply_ops_to_bars(ops)}
    assert folded[BASE] == (BASE, 100.0, 103.0, 97.0, 101.5)
    volume_by_ts = dict(zip(set_volume[0]["cols"]["ts"],
                            set_volume[0]["cols"]["value"]))
    assert volume_by_ts[BASE] == 1700.0

    assert len(view._plotted) == plotted_before
    assert view._partial_ts == BASE + 60       # still names the forming row
    assert all(int(b.ts) != BASE + 5 for b in view._bars)

    # A row the series does not hold is a silent no-op (AR-P31-14).
    view.update_live_bar(_bar(BASE - 60))
    assert view.bridge.flush() is None


# ── P31-T1-08: ticks never reach the alarm / price / persistence path ──────


def test_g_ticks_do_not_evaluate_alarms_or_move_price_or_persist(monkeypatch):
    session, _host = _new_session()
    session.aggregator_for("1 min")
    evaluations = []
    triggered_writes = []
    cache_writes = []

    monkeypatch.setattr(
        "ui.ticker_session.evaluate_alarms",
        lambda prev, cur, alarms: evaluations.append((prev, cur)) or [])
    monkeypatch.setattr(
        AlarmStore, "mark_triggered",
        staticmethod(lambda alarm_id: triggered_writes.append(alarm_id)),
        raising=False)
    monkeypatch.setattr(
        BarCache, "save_bars",
        staticmethod(lambda *a, **k: cache_writes.append((a, k))),
        raising=False)

    session.set_alarms([
        Alarm(id=123, symbol="SPY", price=50.0, direction="above")])
    session.last_chart_price = 40.0
    session._rt_req_id = BAR_REQ

    for i in range(3):
        session.on_tick_price(TICK_REQ, 100.0 + i, trade_ts=BASE + i)

    assert evaluations == []
    assert triggered_writes == []
    assert cache_writes == []
    assert session.last_chart_price == 40.0
    assert session.stream_health.is_live is False

    # The first bar marks the stream live and evaluates exactly as today.
    session.on_realtime_bar(BAR_REQ, BASE, 100.0, 101.0, 99.0, 100.5, 10.0)
    assert session.stream_health.is_live is True
    assert len(evaluations) == 1
    assert session.last_chart_price == 100.5


# ── P31-T1-09: one tick drives every loaded timeframe ──────────────────────


def test_h_one_tick_advances_every_aggregator_and_a_foreign_reqid_none():
    session, _host = _new_session()
    session.aggregator_for("1 min")
    session.aggregator_for("15 mins")
    emitted = _capture(session)

    session.on_tick_price(TICK_REQ, 100.0, trade_ts=BASE)
    session.on_tick_price(TICK_REQ, 101.0, trade_ts=BASE + 1)
    assert _row(session, "1 min").close == 101.0
    assert _row(session, "15 mins").close == 101.0
    assert int(_row(session, "1 min").ts) == BASE
    assert int(_row(session, "15 mins").ts) == BASE

    count = len(emitted)
    session.on_tick_price(TICK_REQ + 1, 200.0, trade_ts=BASE + 2)
    assert len(emitted) == count
    assert _row(session, "1 min").close == 101.0
    assert _row(session, "15 mins").close == 101.0


# ── P31-T1-10: heikin at the boundary is the republish's work ───────────────


def test_e3_heikin_boundary_recomputes_the_whole_series():
    session, _emitted, corrected, forming, _ = _build_boundary("tick_first")

    view = _make_view("1 min")
    view.set_mode("heikin")
    old_1200 = _bar(BASE, o=100.0, h=102.0, l=98.0, c=101.0, v=1500.0)
    view.set_series("heikin", [old_1200, forming])
    view.bridge.flush()

    calls = []

    def _forbidden(bar):
        calls.append(bar)
        return view._tick_candle_cols(bar)

    view._tick_candle_cols = _forbidden
    view.update_live_bar(corrected)
    env = view.bridge.flush()

    candles = next(op for op in env["ops"]
                   if op.get("op") == "set_bars"
                   and op.get("series") == "candles")
    cols = candles["cols"]
    ts_col = cols["ts"]
    i_done = ts_col.index(BASE)
    i_form = ts_col.index(BASE + 60)

    expected = chart_model.heikin_ashi(
        chart_model.candle_display_rows(view._plotted, view._cmap))
    p_done = next(i for i, b in enumerate(view._plotted)
                  if int(b.ts) == BASE)
    p_form = next(i for i, b in enumerate(view._plotted)
                  if int(b.ts) == BASE + 60)

    assert cols["open"][i_done] == expected[p_done][1]
    assert cols["close"][i_done] == expected[p_done][4]
    # The forming row's predecessor changed, so it is re-sent too.
    assert cols["open"][i_form] == expected[p_form][1]
    assert cols["close"][i_form] == expected[p_form][4]
    assert calls == []


# ── P31-T1-11: journey 88's edges ──────────────────────────────────────────


def test_i_old_bucket_bars_are_noops_and_open_bar_clears_closing():
    captured = []
    agg = BarAggregator(
        "SPY", "1 min", on_bar_update=lambda bar, new: captured.append(bar))

    for i, ts in enumerate((0, 60, 120, 180)):
        agg.push(ts, 100.0 + i, 101.0 + i, 99.0 + i, 100.5 + i, 10.0)

    assert agg.current_bar().ts == 180
    assert agg._closing is not None and agg._closing.period_start == 120
    count = len(captured)

    # Two buckets old, and older than the retained bucket: both no-ops.
    agg.push(60, 1.0, 1.0, 1.0, 1.0, 1.0)
    agg.push(0, 1.0, 1.0, 1.0, 1.0, 1.0)
    assert len(captured) == count
    assert agg.current_bar().ts == 180

    # A bar for the open bucket proves no older bar can still arrive.
    agg.push(185, 200.0, 201.0, 199.0, 200.5, 5.0)
    assert agg._closing is None

    # ... so a following bar for the closed bucket is ignored.
    count = len(captured)
    agg.push(125, 1.0, 1.0, 1.0, 1.0, 1.0)
    assert len(captured) == count


def test_i_adopted_week_base_is_mutated_then_replaced_by_a_rollover():
    clock = [MON_1200]
    session, _host = _new_session()
    session._wall_now = lambda: clock[0]
    session.aggregator_for("1 week")
    agg = session._aggregators["1 week"]

    session.set_bars("1 week", [
        _bar(P, o=100.0, h=105.0, l=95.0, c=102.0, v=1000.0,
             timeframe="1 week")])
    assert agg.has_period_base is True
    assert agg.current_bar().ts == P

    # A tick mutates the adopted base — open, volume and the base flag stay.
    session.on_tick_price(TICK_REQ, 110.0, trade_ts=MON_1200 + 60)
    held = agg.current_bar()
    assert held.ts == P
    assert held.open == 100.0
    assert held.high == 110.0
    assert held.close == 110.0
    assert held.volume == 1000.0
    assert agg.has_period_base is True

    # A rollover replaces it and retains the closed state in ``_closing`` —
    # only adopt/drop null the slot (a late week bar can still complete it).
    session._rt_req_id = BAR_REQ
    clock[0] = NEXT_MON_RTH
    session.on_realtime_bar(
        BAR_REQ, NEXT_MON_RTH, 120.0, 121.0, 119.0, 120.5, 50.0)
    assert agg.has_period_base is False
    assert agg._closing is not None
    assert agg._closing.period_start == P
    assert agg.current_bar().ts == NEXT_MON


def test_i_prime_leg_bar_sets_the_span_and_a_later_tick_applies():
    session, _host = _new_session()
    session.aggregator_for("1 min")
    agg = session._aggregators["1 min"]
    session._prime_req_id = 99
    session._prime_timeframe = "1 min"
    session._prime_period_start = BASE
    session._wall_now = lambda: BASE + 30
    emitted = _capture(session)

    session.on_historical_bar(
        99, _hist(BASE, 100.0, 101.0, 99.0, 100.5, 1000.0))

    assert agg.current_bar().ts == BASE
    assert agg._last_bar_span_end == BASE + 5

    # Inside the recorded span: the bar owns it, the tick is ignored.
    count = len(emitted)
    session.on_tick_price(TICK_REQ, 105.0, trade_ts=BASE + 2)
    assert len(emitted) == count
    assert agg.current_bar().close == 100.5

    # At the span's end the tick applies.
    session.on_tick_price(TICK_REQ, 106.0, trade_ts=BASE + 5)
    assert agg.current_bar().close == 106.0
    assert agg.current_bar().high == 106.0

    # Inside the primed minute but after the recorded 5-second span: no
    # realtime bar owns it, so it applies (AP-P31-10, safe by direction).
    session.on_tick_price(TICK_REQ, 107.0, trade_ts=BASE + 30)
    assert agg.current_bar().close == 107.0
    assert agg.current_bar().high == 107.0


# ── P31-T1-13: the docstring names the completed-row republish ─────────────


def test_j_update_live_bar_docstring_names_the_republish():
    doc = inspect.getdoc(LwcChartView.update_live_bar)
    assert doc is not None
    # The tick path is the ops-only path; the completed-row path is an
    # explicit series republish, not an ``update_bar`` (S-P31-8/AR-P31-15).
    assert "set_bars" in doc
    assert "set_volume" in doc
    assert "republish" in doc
    assert "never resent" not in doc
