"""P33 persistence — D126: one designated baseline timeframe (``"1 min"``).

The volume-baseline producer is the session's burst path. D126 makes that
path a no-op except for the one designated ``BASELINE_TIMEFRAME`` aggregator,
so a wall-clock minute is recorded once however many views (or pop-outs) are
open at other timeframes, a coarser bar contributes no sample of its own, and
the warm-up still counts distinct minutes. ``VolumeBaselineService.record``'s
normalisation is deliberately not exercised here beyond what production calls
— the D115.3 arithmetic is unchanged.

The D130/D131 cases below cover the validate-then-one-transaction stores and
the twice-refused non-positive alarm level (P33-T16); the D132 cases
(P33-T17) live in this shared persistence suite too. Each case clears only
its own rows.
"""

from __future__ import annotations

import json
import logging
import sqlite3

import pytest

from data.models import Alarm, Bar, Drawing
from ibkr.contracts import footprint_cache_key
from services.volume_baseline import (
    DEFAULT_Z_THRESHOLD,
    MIN_WARMUP_BARS,
    N_BASELINE_BARS,
    VolumeBaselineService,
    bucket_for_ts,
)
from ui.ticker_session import BASELINE_TIMEFRAME, TickerSession

BASE_TS = 1_760_000_000  # fixed epoch; buckets derived, never wall-clock


class _Host:
    """Minimal session host: shared baseline service + teardown seam."""

    def __init__(self, volume_baseline: VolumeBaselineService):
        self.volume_baseline = volume_baseline
        self.alarm_monitor = None
        self.teardowns: list[str] = []

    def _teardown_session(self, symbol: str) -> None:
        self.teardowns.append(symbol)


class _RecordingBaseline(VolumeBaselineService):
    """Real service that also records the ``(timeframe, ts, volume)`` calls."""

    def __init__(self):
        super().__init__()
        self.records: list[tuple[str, int, float]] = []

    def record(self, resolved_key, ts, timeframe, volume):
        self.records.append((timeframe, int(ts), float(volume)))
        super().record(resolved_key, ts, timeframe, volume)


def _bar(ts, *, volume=1000.0, timeframe="1 min", symbol="D126A",
         close=100.0):
    return Bar(symbol=symbol, timeframe=timeframe, ts=ts, open=close,
               high=close + 0.5, low=close - 0.5, close=close,
               volume=volume)


def _make_session(symbol: str):
    vb = _RecordingBaseline()
    host = _Host(vb)
    session = TickerSession(symbol, host)
    return session, vb, host


def _clear_symbol(symbol: str) -> None:
    from data.db import db

    key = footprint_cache_key(symbol)
    db.conn.execute(
        "DELETE FROM volume_baseline WHERE resolved_contract=?", (key,))
    db.conn.commit()


def _snapshot(key: str):
    from data.db import db

    return db.conn.execute(
        "SELECT resolved_contract, bucket, median, mad, n, samples "
        "FROM volume_baseline WHERE resolved_contract=? ORDER BY bucket",
        (key,),
    ).fetchall()


# ── AC-D126.1 — only the designated aggregator records/evaluates ─────────

def test_p33_t15_01_only_designated_timeframe_records(qapp):
    symbol = "D126A"
    _clear_symbol(symbol)
    try:
        session, vb, _host = _make_session(symbol)
        session.reset_aggregator("1 min")
        session.reset_aggregator("5 mins")

        # A completed 1 min candle (two pushes: the new candle completes the
        # previous one) records exactly one sample.
        session._on_aggregated_bar(_bar(BASE_TS, symbol=symbol), True)
        session._on_aggregated_bar(_bar(BASE_TS + 60, symbol=symbol), True)

        # A completed 5 mins candle is a baseline no-op.
        session._on_aggregated_bar(
            _bar(BASE_TS, timeframe="5 mins", symbol=symbol), True)
        session._on_aggregated_bar(
            _bar(BASE_TS + 300, timeframe="5 mins", symbol=symbol), True)

        assert [tf for tf, _ts, _vol in vb.records] == ["1 min"]
        assert vb.records[0][1] == BASE_TS
        # The non-designated timeframe never even enters the forming map.
        assert set(session._burst_forming) == {"1 min"}
    finally:
        _clear_symbol(symbol)


# ── AC-D126.2 — three views, one minute, one sample ──────────────────────

def test_p33_t15_02_three_views_record_one_sample_per_minute(qapp):
    symbol = "D126B"
    _clear_symbol(symbol)
    try:
        session, vb, _host = _make_session(symbol)
        for timeframe in ("1 min", "5 mins", "1 hour"):
            session.attach_view(object(), timeframe, sync=False)
            session.aggregator_for(timeframe)

        # Advance one wall-clock minute on the designated aggregator.
        session._on_aggregated_bar(_bar(BASE_TS, symbol=symbol), True)
        session._on_aggregated_bar(_bar(BASE_TS + 60, symbol=symbol), True)

        # Overlapping coarser windows close around the same moment.
        session._on_aggregated_bar(
            _bar(BASE_TS, timeframe="5 mins", symbol=symbol), True)
        session._on_aggregated_bar(
            _bar(BASE_TS + 300, timeframe="5 mins", symbol=symbol), True)
        session._on_aggregated_bar(
            _bar(BASE_TS, timeframe="1 hour", symbol=symbol), True)
        session._on_aggregated_bar(
            _bar(BASE_TS + 3600, timeframe="1 hour", symbol=symbol), True)

        key = footprint_cache_key(symbol)
        bucket = bucket_for_ts(BASE_TS)
        assert vb.records == [("1 min", BASE_TS, 1000.0)]
        assert len(vb._samples[(key, bucket)]) == 1
        assert session.view_count == 3
    finally:
        _clear_symbol(symbol)


# ── AC-D126.3 — warm-up counts distinct minutes, not windows ─────────────

def test_p33_t15_03_warmup_counts_distinct_minutes(qapp):
    symbol = "D126C"
    _clear_symbol(symbol)
    try:
        session, vb, _host = _make_session(symbol)
        session.attach_view(object(), "5 mins", sync=False)
        session.aggregator_for("5 mins")

        # A hair-trigger alarm proves no evaluation reached a threshold.
        alarm = Alarm(
            id=None, symbol=symbol, price=0.0, direction="burst",
            kind="volume_burst",
            params={"z_threshold": 0.0, "n": N_BASELINE_BARS},
        )
        session._alarms = [alarm]
        fired: list = []
        session.alarm_triggered.connect(
            lambda _sym, group: fired.extend(group))

        # Fewer distinct minutes than the warm-up number.
        for i in range(MIN_WARMUP_BARS):
            session._on_aggregated_bar(
                _bar(BASE_TS + i * 60, volume=10_000.0, symbol=symbol), True)

        # Overlapping 5 mins windows add nothing, however many close.
        for i in range(3):
            session._on_aggregated_bar(
                _bar(BASE_TS + i * 300, volume=10_000.0,
                     timeframe="5 mins", symbol=symbol), True)
            session._on_aggregated_bar(
                _bar(BASE_TS + (i + 1) * 300, volume=10_000.0,
                     timeframe="5 mins", symbol=symbol), True)

        key = footprint_cache_key(symbol)
        assert vb.baseline(key, BASE_TS + 60) is None
        assert alarm.triggered is False
        assert fired == []
        # Exactly the distinct 1 min completions, never a 5 mins window.
        assert [tf for tf, _ts, _vol in vb.records] == [
            BASELINE_TIMEFRAME] * (MIN_WARMUP_BARS - 1)
    finally:
        _clear_symbol(symbol)


# ── AC-D126.4 — a pop-out at another timeframe cannot move persisted rows ─

def test_p33_t15_04_popout_other_timeframe_cannot_move_persisted_baseline(qapp):
    symbol = "D126D"
    _clear_symbol(symbol)
    try:
        session, vb, host = _make_session(symbol)
        session.reset_aggregator("1 min")
        session._on_aggregated_bar(_bar(BASE_TS, symbol=symbol), True)
        session._on_aggregated_bar(_bar(BASE_TS + 60, symbol=symbol), True)

        key = footprint_cache_key(symbol)
        before = _snapshot(key)
        assert before and before[0][4] == 1  # n == 1

        # Open a pop-out at another timeframe: it gets a view + aggregator
        # and its own completed candles land while it is open.
        popout = object()
        session.attach_view(popout, "5 mins", sync=False)
        session.aggregator_for("5 mins")
        for i in range(3):
            session._on_aggregated_bar(
                _bar(BASE_TS + i * 300, volume=5000.0,
                     timeframe="5 mins", symbol=symbol), True)
            session._on_aggregated_bar(
                _bar(BASE_TS + (i + 1) * 300, volume=5000.0,
                     timeframe="5 mins", symbol=symbol), True)

        # Closing it again must not have changed a persisted byte.
        session.detach_view(popout)
        after = _snapshot(key)

        assert after == before
        assert host.teardowns == [symbol]
        assert vb.records == [("1 min", BASE_TS, 1000.0)]
    finally:
        _clear_symbol(symbol)


# ── AC-D126.5 — burst still fires; the price path is untouched ───────────

def test_p33_t15_05_burst_fires_on_designated_samples_price_unchanged(qapp):
    symbol = "D126E"
    _clear_symbol(symbol)
    try:
        session, vb, _host = _make_session(symbol)
        key = footprint_cache_key(symbol)

        # Warm the designated bucket with same-time-of-day completions, the
        # way repeated live minutes would (test setup through the service).
        for i in range(MIN_WARMUP_BARS):
            vb.record(key, BASE_TS - i * 86400, "1 min", 1000.0)

        burst = Alarm(
            id=None, symbol=symbol, price=0.0, direction="burst",
            kind="volume_burst",
            params={"z_threshold": DEFAULT_Z_THRESHOLD,
                    "n": N_BASELINE_BARS},
        )
        too_strict = Alarm(
            id=None, symbol=symbol, price=0.0, direction="burst",
            kind="volume_burst",
            params={"z_threshold": 1000.0, "n": N_BASELINE_BARS},
        )
        price_alarm = Alarm(
            id=None, symbol=symbol, price=100.5, direction="cross_above")
        session._alarms = [burst, too_strict, price_alarm]
        session.last_chart_price = 99.0

        fired: list = []
        session.alarm_triggered.connect(
            lambda _sym, group: fired.extend(group))

        # At the baseline: z == 0, no burst alarm can fire.
        session._on_aggregated_bar(
            _bar(BASE_TS, volume=1000.0, close=100.0, symbol=symbol), True)
        assert burst.triggered is False and too_strict.triggered is False

        # A real burst on the same forming minute: the shipped threshold
        # fires, the deliberately strict one does not, and the price alarm
        # path is still evaluated alongside.
        session._on_aggregated_bar(
            _bar(BASE_TS, volume=10_000.0, close=101.0, symbol=symbol), False)

        assert burst.triggered is True
        assert too_strict.triggered is False
        assert price_alarm.triggered is True
        assert any(a is burst for a in fired)
        assert not any(a is too_strict for a in fired)
    finally:
        _clear_symbol(symbol)


# ── D130 / D131 (P33-T16): stores validate before writing; a non-positive
# alarm level is refused at the handler and again at the store ────────────

def _db():
    from data.db import db

    return db


def _watchlist_rows():
    return _db().conn.execute(
        "SELECT symbol, category, sort_order FROM watchlist "
        "ORDER BY sort_order"
    ).fetchall()


@pytest.fixture()
def watchlist_snapshot():
    """Preserve the whole watchlist: the D130 cases replace it."""
    db = _db()
    db.conn.commit()
    before = db.conn.execute(
        "SELECT symbol, category, sort_order FROM watchlist "
        "ORDER BY sort_order"
    ).fetchall()
    yield
    db.conn.rollback()
    with db.conn:
        db.conn.execute("DELETE FROM watchlist")
        db.conn.executemany(
            "INSERT INTO watchlist (symbol, category, sort_order) "
            "VALUES (?, ?, ?)",
            before,
        )


# ── AC-D130.1 — a length mismatch raises before any DELETE ───────────────

def test_p33_t16_01_invalid_sort_order_raises_before_delete(watchlist_snapshot):
    db = _db()
    db.set_watchlist(["AAA", "BBB"], sort_order=["0", "1"])
    before = _watchlist_rows()

    with pytest.raises(ValueError):
        db.set_watchlist(["CCC"], sort_order=["0", "1"])

    assert _watchlist_rows() == before
    assert db.conn.in_transaction is False


# ── AC-D130.2 — a failed insert rolls the whole replace back ─────────────

def test_p33_t16_02_failed_insert_rolls_back_the_whole_replace(
        watchlist_snapshot):
    db = _db()
    db.set_watchlist(["OLD1", "OLD2"], sort_order=["0", "1"])
    before = _watchlist_rows()

    db.conn.execute(
        "CREATE TRIGGER p33_t16_reject BEFORE INSERT ON watchlist "
        "WHEN NEW.symbol = 'BOOM' BEGIN SELECT RAISE(ABORT, 'boom'); END"
    )
    db.conn.commit()
    try:
        with pytest.raises(sqlite3.IntegrityError):
            db.set_watchlist(
                ["NEW1", "BOOM", "NEW3"], sort_order=["0", "1", "2"])
    finally:
        db.conn.execute("DROP TRIGGER IF EXISTS p33_t16_reject")
        db.conn.commit()

    # The DELETE and the first insert were rolled back with the failure: the
    # previous rows are intact and no partial list was committed.
    assert _watchlist_rows() == before
    assert db.conn.in_transaction is False


# ── AC-D130.3 — delete_group's two statements are one transaction ────────

def test_p33_t16_03_delete_group_second_statement_rolls_back():
    from data.drawing_store import DrawingStore

    db = _db()
    symbol = "T16DRAW"
    db.conn.execute("DELETE FROM drawings WHERE symbol=?", (symbol,))
    db.conn.execute("DELETE FROM drawing_groups WHERE symbol=?", (symbol,))
    db.conn.commit()
    try:
        gid = DrawingStore.create_group(symbol, "G", 1)
        did = DrawingStore.create_drawing(Drawing(
            symbol=symbol, kind="horizontal", payload={"y": 5.0},
            group_id=gid,
        ))
        db.conn.execute(
            "CREATE TRIGGER p33_t16_no_group_delete "
            "BEFORE DELETE ON drawing_groups "
            f"WHEN OLD.id = {int(gid)} "
            "BEGIN SELECT RAISE(ABORT, 'no delete'); END"
        )
        db.conn.commit()
        try:
            with pytest.raises(sqlite3.IntegrityError):
                DrawingStore.delete_group(gid)
        finally:
            db.conn.execute(
                "DROP TRIGGER IF EXISTS p33_t16_no_group_delete")
            db.conn.commit()

        # The membership write was rolled back with the failed group delete:
        # the drawing is still in the group and the group still exists.
        remaining = DrawingStore.drawings_for_symbol(symbol)
        assert [d.id for d in remaining] == [did]
        assert remaining[0].group_id == gid
        assert [g.id for g in DrawingStore.groups_for_symbol(symbol)] == [gid]
        assert db.conn.in_transaction is False
    finally:
        with db.conn:
            db.conn.execute("DELETE FROM drawings WHERE symbol=?", (symbol,))
            db.conn.execute(
                "DELETE FROM drawing_groups WHERE symbol=?", (symbol,))


# ── AC-D130.4 — a valid replace stores exactly the new rows, in order ────

def test_p33_t16_04_valid_replace_stores_new_rows_in_order(watchlist_snapshot):
    db = _db()
    db.set_watchlist(["OLD"], sort_order=["0"])
    db.set_watchlist(["MSFT", "AAPL", "NVDA"], sort_order=["1", "2", "3"])

    assert _watchlist_rows() == [
        ("MSFT", "EQUITIES", 1),
        ("AAPL", "EQUITIES", 2),
        ("NVDA", "EQUITIES", 3),
    ]
    assert db.get_watchlist() == [
        ("MSFT", "EQUITIES"),
        ("AAPL", "EQUITIES"),
        ("NVDA", "EQUITIES"),
    ]
    assert db.conn.in_transaction is False


# ── AC-D131.1 — the page drag handler refuses the unsafe directions ──────

def test_p33_t16_05_page_alarm_move_refuses_non_positive_and_non_finite(qapp):
    from data.alarm_store import AlarmStore
    from ui.lwc_view import LwcChartView

    db = _db()
    symbol = "T16ALM"
    db.conn.execute("DELETE FROM alarms WHERE symbol=?", (symbol,))
    db.conn.commit()
    view = None
    try:
        alarm = Alarm(id=None, symbol=symbol, price=100.0,
                      direction="cross_above")
        alarm.id = AlarmStore.add(alarm)

        view = LwcChartView()
        moved: list[tuple[int, float]] = []
        view.alarm_controller.moved.connect(
            lambda alarm_id, price: moved.append((alarm_id, price)))
        view.set_alarm_lines([alarm])

        for bad in (-5.0, 0.0, float("nan"), float("inf"), float("-inf")):
            view._on_page_alarm_moved({"id": alarm.id, "price": bad})

        # No signal, no write; the rendered line still reads its stored
        # level (the page re-renders it when no op follows).
        assert moved == []
        assert [a.price for a in view._alarms] == [100.0]
        assert AlarmStore.load(symbol)[0].price == 100.0

        # The smallest legal level is still accepted.
        view._on_page_alarm_moved({"id": alarm.id, "price": 0.0001})
        assert moved == [(alarm.id, 0.0001)]
    finally:
        if view is not None:
            view.deleteLater()
        with db.conn:
            db.conn.execute("DELETE FROM alarms WHERE symbol=?", (symbol,))


# ── AC-D131.3 — the evaluation rule and guards are exactly as shipped ────

def test_p33_t16_07_evaluation_rule_and_guard_unchanged():
    from services.alarm_service import evaluate_alarms

    tiny = Alarm(id=None, symbol="T16EVAL", price=0.0001,
                 direction="cross_above")

    # prev <= level < curr at the smallest legal level.
    assert evaluate_alarms(0.0, 0.0002, [tiny]) == [tiny]
    # The current-side boundary stays exclusive.
    assert evaluate_alarms(0.0, 0.0001, [tiny]) == []
    # The previous-side boundary stays inclusive.
    assert evaluate_alarms(0.0001, 0.0002, [tiny]) == [tiny]
    # The shipped guards are untouched: no previous sample, or a
    # non-positive current sample, evaluates nothing.
    assert evaluate_alarms(None, 0.0002, [tiny]) == []
    assert evaluate_alarms(0.0, 0.0, [tiny]) == []
    assert evaluate_alarms(0.0, -1.0, [tiny]) == []


# ── AC-D131.4 — the alarm-edit dialog clamp is still the editor's rule ────

def test_p33_t16_08_alarm_edit_dialog_clamp_unchanged(qapp):
    from ui.alarm_edit_dialog import AlarmEditDialog

    alarm = Alarm(id=1, symbol="T16DLG", price=100.0,
                  direction="cross_above")
    dialog = AlarmEditDialog(alarm)
    try:
        assert dialog.price_input.minimum() == 0.0001
        assert dialog.price_input.maximum() == 1_000_000
    finally:
        dialog.deleteLater()


# ── D132 (P33-T17): samples are filtered on load and prime, and a baseline
# failure can never skip a bar's price advance or fan-out ──────────────────

def test_p33_t17_01_corrupt_samples_row_loads_finite_only(qapp):
    symbol = "D132A"
    _clear_symbol(symbol)
    key = footprint_cache_key(symbol)
    bucket = bucket_for_ts(BASE_TS)
    from data.db import db

    db.conn.execute(
        "INSERT INTO volume_baseline "
        "(resolved_contract, bucket, median, mad, n, samples, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (key, bucket, 5.0, 0.0, 5,
         '["x", null, 5, NaN, Infinity]', 0),
    )
    db.conn.commit()
    try:
        vb = VolumeBaselineService()

        # baseline() triggers the load; the corrupt row must not raise.
        base = vb.baseline(key, BASE_TS)
        assert list(vb._samples[(key, bucket)]) == [5.0]
        assert list(vb._rolling[key]) == [5.0]
        # One sample is below the warm-up floor, so the usable answer is
        # "no baseline yet" — never an exception.
        assert base is None
        assert vb.evaluate(key, BASE_TS, 10_000.0) == (False, None)
        assert vb.status(key, BASE_TS) == f"warming up (1/{MIN_WARMUP_BARS})"
    finally:
        _clear_symbol(symbol)


def test_p33_t17_02_burst_failure_cannot_skip_bar(qapp, caplog):
    symbol = "D132B"
    _clear_symbol(symbol)
    try:
        session, _vb, _host = _make_session(symbol)

        def _boom(_bar, _is_new):
            raise ValueError("corrupt baseline")

        session._evaluate_burst_alarms = _boom
        emitted: list = []
        session.bar_updated.connect(
            lambda bar, is_new: emitted.append((bar, is_new)))

        session.last_chart_price = 99.0
        bar = _bar(BASE_TS, close=101.25, symbol=symbol)
        with caplog.at_level(logging.WARNING, logger="ui.ticker_session"):
            session._on_aggregated_bar(bar, True)

        # The evaluation failed, but the bar still advanced the price and
        # still fanned out exactly once.
        assert session.last_chart_price == bar.close
        assert emitted == [(bar, True)]
        warnings = [
            record for record in caplog.records
            if record.levelno == logging.WARNING
            and "Volume burst evaluation failed" in record.getMessage()
        ]
        assert len(warnings) == 1
    finally:
        _clear_symbol(symbol)


def test_p33_t17_03_prime_applies_the_same_filter(qapp):
    symbol = "D132C"
    _clear_symbol(symbol)
    key = footprint_cache_key(symbol)
    try:
        vb = VolumeBaselineService()
        corrupt = ["x", None, 5, float("nan"), float("inf")]
        bars = [
            Bar(symbol=symbol, timeframe="1 min", ts=BASE_TS + i * 60,
                open=1.0, high=1.0, low=1.0, close=1.0, volume=value)
            for i, value in enumerate(corrupt)
        ]

        assert vb.prime_from_bars(key, bars) == len(bars)

        # Only the finite numeric volume survived; the other four bars
        # contributed nothing and nothing raised.
        assert vb.is_primed(key)
        valid_bucket = bucket_for_ts(BASE_TS + 2 * 60)
        assert list(vb._samples[(key, valid_bucket)]) == [5.0]
        assert all(
            list(dq) == [5.0]
            for (sample_key, _bucket), dq in vb._samples.items()
            if sample_key == key and list(dq)
        )
        # The persisted row holds only that value too.
        rows = _snapshot(key)
        assert rows and all(json.loads(row[5]) == [5.0] for row in rows)
        assert vb.evaluate(key, BASE_TS + 2 * 60, 5.0) == (False, None)
    finally:
        _clear_symbol(symbol)

