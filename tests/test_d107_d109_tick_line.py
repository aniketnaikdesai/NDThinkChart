"""P31-02 (D107/D109) — the budgeted trade-tick line and its lease.

One ``reqMktData`` per distinct symbol, acquired AFTER the bar line and
refused first at the pool cap; leased on ``(views, RT holders)`` so a pop-out
close can never cancel the main chart's line, and a headless monitor never
holds one. Every lifecycle call is contained: a dead tick line is silence,
never a chart error.
"""

from __future__ import annotations

import itertools
import logging
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from ibkr.pacing import PacingExceeded
from ibkr.stream_health import StreamState
from ibkr.subscription_manager import S0_TICKS
from ui.ticker_session import TickerSession

SYM_A = "LINEA"
SYM_B = "LINEB"
TF = "5 mins"
TF2 = "15 mins"
BASE_TS = 1_760_000_000
NOW_TS = (BASE_TS // 300) * 300


# ── fixtures / fakes ──────────────────────────────────────────────────────


class _MDRecorder:
    """Stand-in for ``MarketDataManager``'s generic market-data path.

    ``req_mkt_data`` hands out deterministic ids; ``raise_next`` fires once
    (a ``PacingExceeded``/``RuntimeError`` scenario) and ``raise_always``
    keeps failing (the hostile-client scenario). ``cancel_mkt_data`` records
    every cancel so "exactly once" is assertable.
    """

    def __init__(self):
        self.contracts = []
        self.cancelled = []
        self._next = itertools.count(9101)
        self.raise_next = None
        self.raise_always = None

    def req_mkt_data(self, contract, generic_ticks=""):
        self.contracts.append(contract)
        exc = None
        if self.raise_next is not None:
            exc, self.raise_next = self.raise_next, None
        elif self.raise_always is not None:
            exc = self.raise_always
        if exc is not None:
            raise exc
        return next(self._next)

    def cancel_mkt_data(self, req_id):
        if req_id is not None:
            self.cancelled.append(req_id)


class _FakeRT:
    def __init__(self, start=6001):
        self._next = itertools.count(start)
        self.subscribed = []
        self.unsubscribed = []

    def subscribe(self, symbol, contract):
        req_id = next(self._next)
        self.subscribed.append((req_id, symbol))
        return req_id

    def unsubscribe(self, req_id):
        self.unsubscribed.append(req_id)

    def cancel_all(self):
        """MainWindow.closeEvent's teardown hook (a real manager cancels all)."""
        return None


class _FakeSubs:
    def __init__(self):
        self.entries = {}
        self.unsubscribed = []

    def subscribe(self, symbol, req_id, kind, reissue=None, rebind=None):
        self.entries[req_id] = (symbol, kind, reissue, rebind)

    def unsubscribe(self, req_id):
        self.unsubscribed.append(req_id)
        self.entries.pop(req_id, None)


class _TickHost:
    """Minimal duck-typed host that PROVIDES the generic-line services.

    AR-P31-11: the tick line is optional for stub hosts, so this suite must
    use a host that actually serves it and assert the call log.
    """

    def __init__(self, guard_answer=True):
        self.rt_manager = _FakeRT()
        self.md_manager = _MDRecorder()
        self.sub_manager = _FakeSubs()
        self._req_to_session = {}
        self._tick_req_to_session = {}
        self.guard_answer = guard_answer
        self.guard_calls = []

    def _guard_md_lines(self, symbol, purpose):
        self.guard_calls.append((symbol, purpose))
        return self.guard_answer

    def _register_req_id(self, req_id, session):
        self._req_to_session[req_id] = session

    def _unregister_req_id(self, req_id):
        self._req_to_session.pop(req_id, None)

    def _register_tick_req_id(self, req_id, session):
        self._tick_req_to_session[req_id] = session

    def _unregister_tick_req_id(self, req_id):
        self._tick_req_to_session.pop(req_id, None)


def _new_session(symbol=SYM_A, guard_answer=True):
    host = _TickHost(guard_answer=guard_answer)
    session = TickerSession(symbol, host)
    session._wave_contract = object()  # no live contract resolution
    return session, host


def _make_window(monkeypatch, qapp, count=None):
    """A real MainWindow with a recording generic-line path and fake RT ids."""
    from ibkr.client import IBApiClient

    monkeypatch.setattr(IBApiClient, "connect", lambda *a, **k: None)
    from ui.main_window import MainWindow

    win = MainWindow()
    win._transport_ready = lambda: True
    rt = _FakeRT()
    win.rt_manager = rt
    rec = _MDRecorder()
    win.md_manager.req_mkt_data = rec.req_mkt_data
    win.md_manager.cancel_mkt_data = rec.cancel_mkt_data
    hids = itertools.count(6101)
    win.md_manager.req_historical_data = lambda *a, **k: next(hids)
    if count is not None:
        # The projection the guard sees is ``_md_line_count() + 1``; forcing
        # the count is the documented seam for the 90/100 thresholds.
        win._md_line_count = lambda: count
    messages = []
    win.status_bar.messageChanged.connect(messages.append)
    win.show()
    qapp.processEvents()
    return win, rec, rt, messages


def _budget_messages(messages):
    return [m for m in messages if "Market-data line" in m]


def _close(win, qapp):
    try:
        win.close()
        qapp.processEvents()
    except Exception:  # pragma: no cover - teardown noise only
        pass


# ── (a) AC-D107.1: one line per distinct symbol ──────────────────────────


def test_one_tick_line_per_symbol_across_windows_and_reloads(monkeypatch, qapp):
    win, rec, rt, messages = _make_window(monkeypatch, qapp)
    try:
        win._now_ts = lambda: NOW_TS
        win.load_chart(SYM_A, TF)
        session = win._sessions[SYM_A]
        tick_id = session.tick_req_id
        assert tick_id is not None
        assert len(rec.contracts) == 1
        assert win.sub_manager.entries_of_type(S0_TICKS) == [(tick_id, SYM_A)]
        assert win._tick_req_to_session == {tick_id: session}

        # Two same-symbol pop-outs on two timeframes open no second line.
        win._open_popout()
        qapp.processEvents()
        win._current_tf = TF2
        win._open_popout()
        qapp.processEvents()
        assert len(win._popouts) == 2
        assert session.tick_req_id == tick_id
        assert len(rec.contracts) == 1
        assert win.sub_manager.entries_of_type(S0_TICKS) == [(tick_id, SYM_A)]

        # One reload of the same chart re-triggers acquisition, not a line.
        win._current_tf = TF
        win.load_chart(SYM_A, TF)
        assert session.tick_req_id == tick_id
        assert len(rec.contracts) == 1
        assert len(win._tick_req_to_session) == 1

        # AC-D107.2's counting half: the tick line is a first-class term.
        base = (
            sum(1 for s in win._sessions.values() if s.rt_req_id is not None)
            + win.watchlist_panel.active_row_count()
            + len(win._option_req_ids)
            + (1 if win._option_spot_req_id is not None else 0)
        )
        assert win._md_line_count() == base + 1

        # A second distinct symbol gets its own line: two and two.
        win.load_chart(SYM_B, TF)
        other = win._sessions[SYM_B]
        other_tick = other.tick_req_id
        assert other_tick is not None and other_tick != tick_id
        assert len(rec.contracts) == 2
        assert len(win.sub_manager.entries_of_type(S0_TICKS)) == 2
        assert len(win._tick_req_to_session) == 2

        # A tick routed on one reqId never reaches the other session.
        other_before = list(other.get_bars(TF))
        win._on_session_tick_price(tick_id, 4, 123.45)
        assert session.get_bars(TF)[-1].close == pytest.approx(123.45)
        assert other.get_bars(TF) == other_before
        win._on_session_tick_price(other_tick, 4, 321.0)
        assert other.get_bars(TF)[-1].close == pytest.approx(321.0)
        assert session.get_bars(TF)[-1].close == pytest.approx(123.45)
        # Non-LAST tick types never advance a candle (A254).
        win._on_session_tick_price(tick_id, 1, 999.0)
        assert session.get_bars(TF)[-1].close == pytest.approx(123.45)
    finally:
        _close(win, qapp)


# ── (b) AC-D107.2: warned at 90–99, refused at 100 ───────────────────────


def test_budget_warning_then_tick_line_refused(monkeypatch, qapp):
    # Projection 95 -> one message naming the symbol; the line subscribes.
    win, rec, rt, messages = _make_window(monkeypatch, qapp, count=94)
    try:
        win._now_ts = lambda: NOW_TS
        win.load_chart(SYM_A, TF)
        session = win._sessions[SYM_A]
        assert session.tick_req_id is not None
        warned = _budget_messages(messages)
        assert len(warned) == 1
        assert SYM_A in warned[0] and "95" in warned[0]
    finally:
        _close(win, qapp)

    # Projection 100 -> the tick line is refused, the bar line is not.
    win2, rec2, rt2, messages2 = _make_window(monkeypatch, qapp, count=99)
    try:
        win2._now_ts = lambda: NOW_TS
        win2.load_chart(SYM_A, TF)
        session2 = win2._sessions[SYM_A]
        assert session2.tick_req_id is None
        assert session2.rt_req_id is not None          # the floor holds
        assert rec2.contracts == []
        assert win2.sub_manager.entries_of_type(S0_TICKS) == []
        assert win2._tick_req_to_session == {}
        assert win2._md_line_count() == 99             # unchanged by refusal
        refused = _budget_messages(messages2)
        assert len(refused) == 1
        assert SYM_A in refused[0] and "100" in refused[0]
    finally:
        _close(win2, qapp)


# ── (c) AC-D107.3: a refusal degrades, never storms, and is not remembered ─


def test_refused_tick_line_degrades_without_storm(monkeypatch, qapp):
    win, rec, rt, messages = _make_window(monkeypatch, qapp, count=99)
    try:
        clock = [NOW_TS]
        win._now_ts = lambda: clock[0]
        win.load_chart(SYM_A, TF)
        session = win._sessions[SYM_A]
        assert session.tick_req_id is None
        assert rec.contracts == []
        assert len(_budget_messages(messages)) == 1

        # 200 ticks and five seconds of fake time issue nothing.
        for i in range(200):
            win._on_session_tick_price(777_777, 4, 100.0 + i * 0.01)
        clock[0] += 5
        qapp.processEvents()
        assert rec.contracts == []
        assert len(_budget_messages(messages)) == 1

        # The bar still advances the chart at the 5-second cadence.
        rt_id = session.rt_req_id
        win._on_realtime_bar(
            rt_id, NOW_TS + 1, 99.0, 100.5, 98.5, 100.0, 25.0, 100.0, 3,
        )
        assert session.get_bars(TF)[-1].close == pytest.approx(100.0)

        # A freed line changes the NEXT trigger's outcome (not a watcher):
        # the reload's live-feed step re-assesses and subscribes the tick line.
        # (A same-triple ``load_chart`` coalesces into the running backfill
        # wave and returns before step 3, so drive that step directly.)
        win._md_line_count = lambda: 0
        win._attach_live_feed(SYM_A, object())
        assert session.tick_req_id is not None
        assert len(rec.contracts) == 1
        assert len(_budget_messages(messages)) == 1
    finally:
        _close(win, qapp)


# ── (d) AC-D107.3: one PacingExceeded retry, never a stack ──────────────


def test_pacing_exceeded_defers_exactly_one_retry(monkeypatch, qapp):
    import ui.ticker_session as ts_module

    session, host = _new_session()
    session.attach_view(MagicMock(), TF)

    calls = []

    def _single_shot(delay_ms, callback):
        calls.append((delay_ms, callback))

    # Patch after construction (the session's own QTimers are already built).
    monkeypatch.setattr(
        ts_module, "QTimer", SimpleNamespace(singleShot=_single_shot)
    )

    host.md_manager.raise_next = PacingExceeded(0.4)
    session.ensure_rt_subscribed()

    assert session.tick_req_id is None
    assert session._tick_retry_pending is True
    assert len(calls) == 1
    delay_ms, retry = calls[0]
    assert delay_ms >= 250

    # A second sync in the same turn schedules nothing.
    session._sync_tick_line()
    assert len(calls) == 1

    retry()
    assert session.tick_req_id is not None
    assert session._tick_retry_pending is False
    assert len(host.md_manager.contracts) == 2       # refused once, issued once
    kinds = [entry[1] for entry in host.sub_manager.entries.values()]
    assert kinds.count(S0_TICKS) == 1


# ── (d2) RC-7: a hostile client never escapes the lifecycle ──────────────


def test_hostile_client_never_escapes_tick_lifecycle(
        caplog, monkeypatch, qapp):
    session, host = _new_session()
    session.attach_view(MagicMock(), TF)
    host.md_manager.raise_next = RuntimeError("reqMktData blew up")

    with caplog.at_level(logging.WARNING):
        session.ensure_rt_subscribed()               # must return normally

    assert session.tick_req_id is None
    assert session.rt_req_id is not None
    assert session._rt_holders == 1
    rt_id = session.rt_req_id
    warnings = [
        r for r in caplog.records
        if "Tick line subscribe failed" in r.getMessage()
    ]
    assert len(warnings) == 1
    assert SYM_A in warnings[0].getMessage()
    assert "RuntimeError" in warnings[0].getMessage()

    session.release_rt()
    assert session.rt_req_id is None
    assert host.rt_manager.unsubscribed == [rt_id]

    # A second raise during a detach_view-triggered sync is contained too.
    session2, host2 = _new_session()
    session2.attach_view(MagicMock(), TF)
    session2.attach_view(MagicMock(), TF2)
    session2._rt_req_id = 4242
    session2._rt_holders = 2
    host2.md_manager.raise_always = RuntimeError("still hostile")
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        session2.detach_view(session2.views[1])      # one view still attached
    assert session2.tick_req_id is None
    assert any(
        "Tick line subscribe failed" in r.getMessage()
        for r in caplog.records
    )


# ── (e) AC-D109.1: a pop-out close releases only its own hold ────────────


def test_popout_close_keeps_main_tick_line_last_release_cancels_once(
        monkeypatch, qapp):
    win, rec, rt, messages = _make_window(monkeypatch, qapp)
    try:
        win._now_ts = lambda: NOW_TS
        win.load_chart(SYM_A, TF)
        session = win._sessions[SYM_A]
        tick_id = session.tick_req_id
        rt_id = session.rt_req_id
        assert tick_id is not None and rt_id is not None
        assert len(rt.subscribed) == 1

        win._open_popout()
        qapp.processEvents()
        assert session._rt_holders == 2

        popout = win._popouts[0]
        popout.close()
        qapp.processEvents()
        assert session._rt_holders == 1
        assert session.tick_req_id == tick_id
        assert len(rec.contracts) == 1                 # no second tick line
        assert rec.cancelled == []                     # no tick cancel
        assert len(rt.subscribed) == 1                 # no second bar line
        assert rt.unsubscribed == []

        # The main chart still advances on ticks.
        win._on_session_tick_price(tick_id, 4, 177.5)
        assert session.get_bars(TF)[-1].close == pytest.approx(177.5)

        # The last holder's release cancels both lines exactly once.
        session.release_rt()
        assert session._rt_holders == 0
        assert rt.unsubscribed == [rt_id]
        assert rec.cancelled == [tick_id]
        assert session.tick_req_id is None

        # A double release never goes below zero and cancels nothing further.
        session.release_rt()
        assert session._rt_holders == 0
        assert rt.unsubscribed == [rt_id]
        assert rec.cancelled == [tick_id]
    finally:
        _close(win, qapp)


# ── (f) AC-D109.2: a failed attach releases only what it took ────────────


def test_failed_attach_releases_only_its_own_hold(monkeypatch, qapp):
    session, host = _new_session()
    session.attach_view(MagicMock(), TF)
    session.ensure_rt_subscribed()                     # main hold + tick line
    tick_id = session.tick_req_id
    assert tick_id is not None
    pre_holders = session._rt_holders

    # An attach that acquires its hold and then raises: the pop-out's frozen
    # unwind releases that one hold and detaches its view.
    popout_view = MagicMock()
    session.attach_view(popout_view, TF2)
    session.ensure_rt_subscribed()
    assert session._rt_holders == pre_holders + 1
    session.release_rt()
    session.detach_view(popout_view)

    assert session._rt_holders == pre_holders
    assert session.tick_req_id == tick_id
    assert host._tick_req_to_session == {tick_id: session}
    assert host.md_manager.cancelled == []

    # An attach that raises BEFORE acquiring releases nothing.
    before = (
        len(host.md_manager.contracts),
        list(host.md_manager.cancelled),
        session._rt_holders,
        session.tick_req_id,
    )
    early_view = MagicMock()
    session.attach_view(early_view, TF2)
    # The failure happens here, before ensure_rt_subscribed().
    session.detach_view(early_view)
    assert (
        len(host.md_manager.contracts),
        list(host.md_manager.cancelled),
        session._rt_holders,
        session.tick_req_id,
    ) == before


# ── (g) A252: a headless monitor holds no tick line ─────────────────────


def test_headless_monitor_holds_no_tick_line():
    session, host = _new_session()
    session.monitored = True
    session._rt_req_id = 4242
    session._rt_holders = 1

    session._sync_tick_line()
    assert session.tick_req_id is None
    assert host.md_manager.contracts == []

    session.release_rt()
    assert session._rt_holders == 0
    assert session.tick_req_id is None
    assert host.md_manager.cancelled == []             # the monitor cancels none

    # Once a view attaches and holds, the line appears.
    session.attach_view(MagicMock(), TF)
    session.ensure_rt_subscribed()
    assert session.tick_req_id is not None
    assert len(host.md_manager.contracts) == 1


# ── (h) reconnect: the replay re-issues and rebinds a live line ─────────


def test_replay_reissues_live_tick_line_and_rebinds(monkeypatch, qapp):
    from ibkr import pacing

    monkeypatch.setattr(
        pacing.pacing_manager, "realtime_wait_for_slots", lambda n: 0.0
    )
    monkeypatch.setattr(
        pacing.pacing_manager, "generic_wait_for_batch", lambda n: 0.0
    )

    win, rec, rt, messages = _make_window(monkeypatch, qapp)
    try:
        win._now_ts = lambda: NOW_TS
        win.load_chart(SYM_A, TF)
        session = win._sessions[SYM_A]
        old_tick = session.tick_req_id
        old_rt = session.rt_req_id
        assert old_tick is not None and old_rt is not None

        win._replay_subscriptions()

        new_tick = session.tick_req_id
        assert new_tick is not None and new_tick != old_tick
        assert rec.cancelled == [old_tick]
        assert win.sub_manager.entries_of_type(S0_TICKS) == [
            (new_tick, SYM_A)
        ]
        assert win._tick_req_to_session == {new_tick: session}
        assert old_rt in rt.unsubscribed
    finally:
        _close(win, qapp)

    # A line refused before the drop: the replay issues no tick line at all.
    win2, rec2, rt2, messages2 = _make_window(monkeypatch, qapp, count=99)
    try:
        win2._now_ts = lambda: NOW_TS
        win2.load_chart(SYM_A, TF)
        session2 = win2._sessions[SYM_A]
        assert session2.tick_req_id is None
        win2._replay_subscriptions()
        assert session2.tick_req_id is None
        assert win2.sub_manager.entries_of_type(S0_TICKS) == []
        assert rec2.contracts == []
    finally:
        _close(win2, qapp)


# ── (i) an error on the tick line is silence, not a chart error ──────────


def test_tick_line_error_is_silent_but_bar_error_is_not(monkeypatch, qapp):
    win, rec, rt, messages = _make_window(monkeypatch, qapp)
    try:
        win._now_ts = lambda: NOW_TS
        win.load_chart(SYM_A, TF)
        session = win._sessions[SYM_A]
        tick_id = session.tick_req_id
        rt_id = session.rt_req_id
        assert tick_id is not None and rt_id is not None

        messages.clear()
        failed_before = set(session._backfill_failed_req_ids)
        win._on_error(tick_id, 354, "tick line died")
        assert messages == []
        assert win._rt_retry_timer.isActive() is False
        assert session._backfill_failed_req_ids == failed_before
        assert session.stream_health.state != StreamState.FAILED

        win._on_error(rt_id, 354, "bar line died")
        assert any("Realtime stream failed" in m for m in messages)
        assert session.stream_health.state == StreamState.FAILED
    finally:
        _close(win, qapp)
