"""P31-03 — the page path and the bounded replay source (S-P31-6, D108).

The Python half proves the log's one rule over both entry shapes: a
``set_bars``/``set_volume``/``clear`` for a series drops that series' earlier
entries in place (rebuilding the live index from the survivors), and a live
``update_bar`` rewrites its ``(series, ts)`` slot.  The view half proves the
shared-session fan-out: one tick moves every loaded timeframe's forming
candle, a mid-bucket attach paints it, and the bridge's coalescer bounds a
100-tick burst.  The page half lives in
``chart_assets/lwc/historical_row.test.js``.

AC map (the wave file's ``tests`` array):

* ``P31-T3-01``/``-02`` — AC-D108.1/AC-D108.2: two views, one tick; a
  third view attached mid-bucket paints the session tail.
* ``P31-T3-03`` — AC-D105.2: a 100-tick burst crosses as one emission and
  at most one ``update_bar`` per series, and the log grows by keys.
* ``P31-T3-04`` — S-P31-6: replay equivalence against the full arrival list.
* ``P31-T3-05`` — S-P31-6: RC-2's exact sequence (a replace resets the run).
* ``P31-T3-06`` — S-P31-6: 200 boundary republishes leave the log bounded.
* ``P31-T3-07`` — S-P31-6: a stale live index degrades to an append.
* ``P31-T3-08`` — S-P31-6: a replace after updates keeps only its run.
* ``P31-T3-09`` — DG140: the structural fence's positive half.
"""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt6.QtWidgets import QApplication

from data.models import Bar
from ui.lwc_bridge import (
    LwBridge,
    apply_ops_to_bars,
    candle_update_op,
    candles_set_op,
    volume_set_op,
)
from ui.lwc_view import LwcChartView
from ui.ticker_session import TickerSession

REPO = Path(__file__).resolve().parent.parent

# 2026-06-01 12:00 ET — a bucket start for ``1 min`` and ``15 mins`` alike.
MON_1200 = 1_780_329_600
TICK_REQ = 7


@pytest.fixture(scope="session", autouse=True)
def _qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication(["pytest"])
    return app


# ── harness ────────────────────────────────────────────────────────────────


def _bar(ts, o=100.0, h=101.0, l=99.0, c=100.5, v=10.0, timeframe="1 min"):
    return Bar("SPY", timeframe, int(ts), open=o, high=h, low=l, close=c,
               volume=v)


def _candle_update(ts, c, o=100.0, h=101.0, l=99.0):
    return candle_update_op(_bar(ts, o=o, h=h, l=l, c=c))


def _volume_update(ts, value):
    return {
        "op": "update_bar",
        "series": "volume",
        "cols": {"ts": [int(ts)], "value": [float(value)]},
    }


def _volume_rows(rows):
    return {
        "op": "set_volume",
        "series": "volume",
        "cols": {
            "ts": [int(ts) for ts, _value in rows],
            "value": [float(value) for _ts, value in rows],
        },
    }


def _directive():
    return {"op": "set_visible_range", "range": {"from": 0, "to": 1},
            "following": True}


def _make_host():
    host = SimpleNamespace()
    host._req_to_session = {}
    host._register_req_id = (
        lambda req_id, sess: host._req_to_session.__setitem__(req_id, sess))
    host._unregister_req_id = (
        lambda req_id: host._req_to_session.pop(req_id, None))
    return host


def _make_session(wall=MON_1200):
    host = _make_host()
    session = TickerSession("SPY", host)
    session._wave_contract = object()
    session._wall_now = lambda: wall
    session._tick_req_id = TICK_REQ
    return session


def _make_view(timeframe="1 min"):
    view = LwcChartView()
    view.bridge.set_ready(True)
    view.set_symbol("SPY")
    view.set_timeframe(timeframe)
    return view


def _connect_view(session, view, timeframe):
    """Wire the fan-out with production's per-timeframe filter.

    ``main_window``/``popout_window`` drop a bar whose timeframe is not the
    window's before calling ``update_last_bar``; the shared session emits the
    forming bar for every loaded timeframe, so the harness must filter too.
    """
    def _on_bar(bar, is_new_candle):
        if bar.timeframe != timeframe:
            return
        view.update_last_bar(bar, is_new_candle)

    session.bar_updated.connect(_on_bar)
    return _on_bar


def _attach(session, timeframe, bars):
    """Seed the session series, attach a host-free view, wire the fan-out."""
    session.set_bars(timeframe, bars)
    view = _make_view(timeframe)
    session.attach_view(view, timeframe, sync=True)
    _connect_view(session, view, timeframe)
    return view


# ── (a) AC-D108.1 / AC-D108.2: one tick, two timeframes, one ingress ────────


def test_a_two_views_one_tick_and_a_mid_bucket_attach():
    session = _make_session()
    session.aggregator_for("1 min")
    session.aggregator_for("15 mins")
    view_1m = _attach(session, "1 min", [_bar(MON_1200, timeframe="1 min")])
    view_15m = _attach(session, "15 mins",
                       [_bar(MON_1200, timeframe="15 mins")])
    emitted = []
    session.bar_updated.connect(lambda bar, new: emitted.append((bar, new)))

    # 12:01:30 is in the 1 min bucket 12:01 and the 15 mins bucket 12:00.
    tick_ts = MON_1200 + 90
    session.on_tick_price(TICK_REQ, 100.75, trade_ts=tick_ts)

    assert view_1m._bars[-1].close == 100.75
    assert view_1m._bars[-1].ts == MON_1200 + 60
    assert view_15m._bars[-1].close == 100.75
    assert view_15m._bars[-1].ts == MON_1200
    assert view_1m._bars[-1].timeframe == "1 min"
    assert view_15m._bars[-1].timeframe == "15 mins"
    assert all(b.timeframe != "15 mins" for b in view_1m._bars)
    assert all(b.timeframe != "1 min" for b in view_15m._bars)

    # One emission per *changed timeframe* — a second view costs no ingress.
    changed = {bar.timeframe for bar, _new in emitted}
    assert changed == {"1 min", "15 mins"}
    assert len(emitted) == 2, "one emission per changed timeframe, not per view"

    # A third view attached mid-bucket paints the tick-built forming row.
    emitted.clear()
    view_3 = _make_view("15 mins")
    session.attach_view(view_3, "15 mins", sync=True)
    _connect_view(session, view_3, "15 mins")
    tail = session.get_bars("15 mins")[-1]
    assert view_3._bars[-1].ts == tail.ts
    assert view_3._bars[-1].close == tail.close
    assert view_3._bars[-1].high == tail.high
    assert view_3._bars[-1].low == tail.low

    session.on_tick_price(TICK_REQ, 100.90, trade_ts=tick_ts + 1)
    assert len(emitted) == 2, "the third view adds no extra ingress"
    assert view_3._bars[-1].close == 100.90


# ── (b) AC-D105.2: a 100-tick burst is one emission, two encoded ops ────────


def test_b_hundred_tick_burst_is_bounded_at_the_bridge():
    view = _make_view("1 min")
    view.set_series("candles", [_bar(MON_1200)])
    view.bridge.flush()
    before_emissions = view.bridge.counters()["emissions"]
    before_emitted = view.bridge.counters()["emitted"]
    before_log = len(view.bridge.replay_log())

    for i in range(100):
        # A distinct price per tick, same span/row.
        view.update_live_bar(_bar(MON_1200, c=100.0 + i * 0.01))

    env = view.bridge.flush()
    assert env is not None
    counters = view.bridge.counters()
    assert counters["emissions"] == before_emissions + 1
    assert counters["emitted"] - before_emitted <= 2, (
        "one update_bar per series — never one per tick")
    grown = len(view.bridge.replay_log()) - before_log
    assert grown <= 2, "log grows by distinct (series, ts) keys, not by 200"
    assert grown < 200

    # One more tick + flush adds exactly one emission; the log slot rewrites.
    view.update_live_bar(_bar(MON_1200, c=101.5))
    assert view.bridge.flush() is not None
    assert view.bridge.counters()["emissions"] == before_emissions + 2
    assert len(view.bridge.replay_log()) - before_log == grown

    # An empty flush adds nothing.
    assert view.bridge.flush() is None
    assert view.bridge.counters()["emissions"] == before_emissions + 2


# ── (c) S-P31-6: replay equivalence over both entry shapes ─────────────────


def test_c_compacted_log_replays_like_the_full_arrival_list():
    b = LwBridge()
    rows = [_bar(MON_1200), _bar(MON_1200 + 60)]
    full = [
        candles_set_op(rows),
        _candle_update(MON_1200, 1.0),
        _directive(),
        _candle_update(MON_1200, 2.0),
        _candle_update(MON_1200 + 60, 3.0),
    ]
    b.send_ops(full)

    log = b.replay_log()
    assert len(log) == 4, "the (series, ts) slots collapsed"
    # The set_bars replace stays first; the two live keys keep arrival order;
    # the directive keeps its place.
    assert [op["op"] for op in log] == [
        "set_bars", "update_bar", "set_visible_range", "update_bar",
    ]
    assert log[0] == full[0]
    assert log[1] == full[3], "last-wins per (series, ts)"
    assert log[2] == full[2]
    assert log[3] == full[4]
    assert apply_ops_to_bars(log) == apply_ops_to_bars(full)
    for logged in log:
        assert set(logged) <= {
            "op", "series", "cols", "range", "following", "ts", "partial",
        }, "no key is added on the log"


# ── (c2) S-P31-6 / RC-2: a replace resets its series' run ──────────────────


def test_c2_rc2_replace_sequence_replays_to_the_new_value():
    b = LwBridge()
    rows = [_bar(100, c=9.0), _bar(200, c=9.0)]
    full = [
        _candle_update(100, 1.0),
        candles_set_op(rows),
        _candle_update(100, 2.0),
    ]
    b.send_ops(full)

    log = b.replay_log()
    # The replace dropped the pre-replace update, so the post-replace update
    # is an append: the replace plus its run — two entries, not three.
    assert len(log) == 2
    assert [op["op"] for op in log] == ["set_bars", "update_bar"]
    folded = {row[0]: row for row in apply_ops_to_bars(log)}
    assert folded[100] == (100, 100.0, 101.0, 99.0, 2.0)
    assert folded[200] == (200, 100.0, 101.0, 99.0, 9.0)
    assert apply_ops_to_bars(log) == apply_ops_to_bars(full)

    # A set_volume-only replace empties only the volume series' slots.
    b2 = LwBridge()
    b2.send_ops([
        _candle_update(100, 1.0),
        _volume_update(100, 1.0),
        _volume_rows([(100, 9.0), (200, 9.0)]),
    ])
    log2 = b2.replay_log()
    assert [op["series"] for op in log2] == ["candles", "volume"]
    assert log2[0]["op"] == "update_bar"
    assert log2[1]["op"] == "set_volume"

    # A clear empties its own series' slots only.
    b3 = LwBridge()
    b3.send_ops([
        _candle_update(100, 1.0),
        _volume_update(100, 1.0),
        {"op": "clear", "series": "candles"},
    ])
    log3 = b3.replay_log()
    assert [op["op"] for op in log3] == ["update_bar", "clear"]
    assert log3[0]["series"] == "volume"
    assert apply_ops_to_bars(log3) == []


# ── (c3) S-P31-6 / RC-13: 200 boundary republishes cannot grow the log ─────


def test_c3_two_hundred_boundary_republishes_leave_the_log_bounded():
    b = LwBridge()
    rows = [_bar(MON_1200 + i * 60, c=100.0 + i * 0.01) for i in range(300)]
    all_sent = []
    length_after_20 = None

    for cycle in range(200):
        tail_ts = MON_1200 + (cycle % 300) * 60
        # A couple of live updates before the boundary replace.
        updates = [_candle_update(tail_ts, 200.0 + cycle),
                   _candle_update(tail_ts + 60, 201.0 + cycle)]
        cycle_rows = list(rows)
        cycle_rows[0] = _bar(MON_1200, c=300.0 + cycle)
        replace = [
            candles_set_op(cycle_rows),
            volume_set_op(cycle_rows),
        ]
        ops = updates + replace
        b.send_ops(ops)
        all_sent.extend(ops)
        if cycle == 19:
            length_after_20 = len(b.replay_log())

    final_len = len(b.replay_log())
    assert length_after_20 == final_len == 2, (
        "one replace entry per series, however many boundaries pass")
    assert final_len <= 2 * (1 + 0), "never 2 * 200"
    assert apply_ops_to_bars(b.replay_log()) == apply_ops_to_bars(all_sent)
    newest = candles_set_op(cycle_rows)
    log = b.replay_log()
    newest_set = [op for op in log if op.get("op") == "set_bars"][-1]
    assert newest_set["cols"] == newest["cols"], (
        "the candle rows are the newest set_bars' rows plus later updates")

    # The index still resolves after the drops: a new live key appends, a
    # second same-key op rewrites its slot (one entry, not two).
    new_ts = MON_1200 + 299 * 60
    b.send_ops([_candle_update(new_ts, 400.0)])
    assert len(b.replay_log()) == final_len + 1
    b.send_ops([_candle_update(new_ts, 401.0)])
    assert len(b.replay_log()) == final_len + 1, "the slot was rewritten"
    assert {row[0]: row for row in apply_ops_to_bars(b.replay_log())}[new_ts][-1] == 401.0


# ── (d) S-P31-6: a stale index degrades to an append ───────────────────────


def test_d_stale_index_degrades_to_an_append():
    b = LwBridge()
    b.send_ops([_candle_update(100, 1.0)])
    assert len(b.replay_log()) == 1 and b._live_log_index["candles"][100] == 0

    b._op_log.clear()             # the release_resources shape
    b.send_ops([_candle_update(100, 2.0)])   # the index still names slot 0

    log = b.replay_log()
    assert len(log) == 1
    assert apply_ops_to_bars(log)[0][-1] == 2.0
    assert b._live_log_index["candles"][100] == 0


# ── (e) S-P31-6 / RC-2: a replace after updates keeps only its run ─────────


def test_e_replace_after_updates_is_not_clobbered_back():
    b = LwBridge()
    for value in (1.0, 2.0, 3.0):
        b.send_ops([_candle_update(100, value)])
    assert len(b.replay_log()) == 1, "same-key updates share one slot"

    replace_rows = [_bar(100, c=9.0), _bar(200, c=9.0)]
    b.send_ops([candles_set_op(replace_rows)])
    assert len(b.replay_log()) == 1
    folded = {row[0]: row for row in apply_ops_to_bars(b.replay_log())}
    assert folded[100][-1] == 9.0, "the pre-replace value is gone"

    b.send_ops([_candle_update(100, 4.0)])
    log = b.replay_log()
    assert [op["op"] for op in log] == ["set_bars", "update_bar"]
    folded = {row[0]: row for row in apply_ops_to_bars(log)}
    assert folded[100][-1] == 4.0
    assert folded[200][-1] == 9.0


# ── (f) DG140: the structural fence's positive half ────────────────────────


def _production_files():
    for directory in ("ui", "services", "data", "ibkr"):
        yield from sorted((REPO / directory).glob("*.py"))


def _op_literals(tree):
    """Every ``ast.Dict`` constructing ``{"op": "update_bar", series: ...}``."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        keys = {}
        for key, value in zip(node.keys, node.values):
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                keys[key.value] = value
        op_value = keys.get("op")
        if (isinstance(op_value, ast.Constant)
                and op_value.value == "update_bar" and "series" in keys):
            yield node


def test_f_op_construction_belongs_to_the_two_view_modules():
    constructing = set()
    for path in _production_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if any(True for _ in _op_literals(tree)):
            constructing.add(str(path.relative_to(REPO)).replace("\\", "/"))
    assert constructing == {"ui/lwc_view.py", "ui/lwc_bridge.py"}


def test_f_session_never_talks_to_the_page_or_names_the_coalesce():
    ticker = REPO / "ui" / "ticker_session.py"
    tree = ast.parse(ticker.read_text(encoding="utf-8"))
    attrs = {node.attr for node in ast.walk(tree)
             if isinstance(node, ast.Attribute)}
    assert "send_ops" not in attrs
    assert "send_channel" not in attrs
    assert not any(True for _ in _op_literals(tree)), (
        "the session constructs no page op")
    names = {node.id for node in ast.walk(tree)
             if isinstance(node, ast.Name)}
    assert "COALESCE_MS" not in names and "COALESCE_MS" not in attrs

    timers = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        value = node.value
        if (isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
                and value.func.id == "QTimer"):
            for target in node.targets:
                if isinstance(target, ast.Attribute):
                    timers.add(target.attr)
    assert timers == {
        "_history_wave_timer", "_silence_timer", "_wave_continue_timer",
        "_prime_timer",
    }, "no tick-side timer may be added (DG140)"
