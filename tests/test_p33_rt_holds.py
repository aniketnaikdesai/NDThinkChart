"""P33-08 (D112 / D116 / D117) — the realtime-hold state machine.

One acquisition latch per session tenure (``MainWindow._rt_hold_acquired``),
an increment-never-assign refcount on ``TickerSession.ensure_rt_subscribed``,
a bounded retry for every session (not just the primary), FAILED recovery with
the EXHAUSTED mechanics, and a coalesced identical-triple reload that recovers
a terminal stream without cancelling or re-planning anything.

Harness: a real offscreen ``MainWindow`` and real ``TickerSession`` objects, a
recording realtime manager (so subscribe/unsubscribe per reqId — and therefore
the live set — is observable), and a recording generic market-data path for the
tick line. No wall-clock waits: the deferred retries are fired by hand.
"""

from __future__ import annotations

import itertools

import pytest

from ibkr.pacing import PacingExceeded
from ibkr.stream_health import MAX_RETRY_ATTEMPTS, StreamState

SYMBOL = "RTHOLD"
OTHER = "RTHLD2"
THIRD = "RTHLD3"
TF = "5 mins"
BASE_TS = 1_760_000_000
NOW_TS = (BASE_TS // 300) * 300


class _FakeRtManager:
    """Records subscribe/unsubscribe per reqId; ``live`` is the open set."""

    def __init__(self, first_id: int = 6001):
        self._ids = itertools.count(first_id)
        self.subscribed: list[int] = []
        self.unsubscribed: list[int] = []

    def subscribe(self, symbol, contract=None, *args, **kwargs) -> int:
        req_id = next(self._ids)
        self.subscribed.append(req_id)
        return req_id

    def unsubscribe(self, req_id: int) -> None:
        self.unsubscribed.append(req_id)

    def cancel_all(self) -> None:
        return None

    @property
    def live(self) -> set[int]:
        return set(self.subscribed) - set(self.unsubscribed)


def _make_window(monkeypatch, qapp):
    from ibkr.client import IBApiClient

    monkeypatch.setattr(IBApiClient, "connect", lambda *a, **k: None)
    from ui.main_window import MainWindow

    win = MainWindow()
    win._transport_ready = lambda: True
    win.rt_manager = _FakeRtManager()
    hids = itertools.count(6101)
    win.md_manager.req_historical_data = lambda *a, **k: next(hids)
    tids = itertools.count(9101)
    win._tick_cancels: list[int] = []
    win.md_manager.req_mkt_data = lambda *a, **k: next(tids)
    win.md_manager.cancel_mkt_data = lambda rid: win._tick_cancels.append(rid)
    win.show()
    qapp.processEvents()
    win._now_ts = lambda: NOW_TS
    return win


def _load_main(win, qapp):
    """Load the main chart: exactly one hold, and the latch is set."""
    win.load_chart(SYMBOL, TF)
    qapp.processEvents()
    session = win._sessions[SYMBOL]
    assert session._rt_holders == 1, "main chart must own the baseline hold"
    assert win._rt_hold_acquired is True, "the attach path must set the latch"
    return session


def _count_releases(session) -> list:
    """Record every ``release_rt`` call (with the holder count it saw)."""
    releases: list[int] = []
    real = session.release_rt

    def counting():
        releases.append(session._rt_holders)
        return real()

    session.release_rt = counting
    return releases


# ── T8-01 / AC-D112.1: the three no-hold exits ────────────────────────────


@pytest.mark.parametrize("exit_kind", ["contract", "transport", "pacing"])
def test_t8_01_no_hold_exits_never_release_or_unsubscribe(
        monkeypatch, qapp, exit_kind):
    """Each no-hold exit leaves the latch unset; a switch releases nothing."""
    win = _make_window(monkeypatch, qapp)
    try:
        session = win.get_or_create_session(SYMBOL)
        releases = _count_releases(session)
        if exit_kind == "contract":
            # The 200-rejected path: prepare_load resets the flag, so set it
            # at the point the load would have learned it (before the attach).
            real_prepare = session.prepare_load

            def _prepare(timeframe):
                real_prepare(timeframe)
                session._contract_rejected_200 = True

            session.prepare_load = _prepare
        elif exit_kind == "transport":
            win._transport_ready = lambda: False
        else:
            def _raise():
                raise PacingExceeded(30.0)

            session.ensure_rt_subscribed = _raise

        win.load_chart(SYMBOL, TF)
        qapp.processEvents()

        assert win._rt_hold_acquired is False, exit_kind
        assert win.rt_manager.subscribed == [], exit_kind

        # Switch away: the latch licences no release, so no unsubscribe is
        # issued for a line this load never held.
        win.load_chart(OTHER, TF)
        qapp.processEvents()

        assert releases == [], exit_kind
        assert win.rt_manager.unsubscribed == [], exit_kind
        # The OTHER load may legitimately acquire its own latch; the no-hold
        # SYMBOL session was never released (asserted above).
    finally:
        win.close()


# ── T8-02 / AC-D112.2: the fresh branch increments, never assigns ──────────


def test_t8_02_fresh_branch_with_existing_holder_increments(
        monkeypatch, qapp):
    """``_rt_req_id is None`` + one holder: a new attach makes two."""
    win = _make_window(monkeypatch, qapp)
    try:
        session = win.get_or_create_session(SYMBOL)
        session._wave_contract = object()
        session._rt_req_id = None
        session._rt_holders = 1

        req_id = session.ensure_rt_subscribed()

        assert req_id is not None
        assert win.rt_manager.subscribed == [req_id]
        assert session._rt_holders == 2, "never reset the count to 1"
    finally:
        win.close()


# ── T8-03 / AC-D112.3: trigger A — the deferred main attach ────────────────


def test_t8_03_trigger_a_deferred_main_attach_spares_the_popout_line(
        monkeypatch, qapp):
    """A pop-out's reqId survives the main chart switching away."""
    win = _make_window(monkeypatch, qapp)
    try:
        session = win.get_or_create_session(SYMBOL)
        calls = {"n": 0}
        real = session.ensure_rt_subscribed

        def _flaky():
            calls["n"] += 1
            if calls["n"] == 1:
                raise PacingExceeded(30.0)
            return real()

        session.ensure_rt_subscribed = _flaky

        win.load_chart(SYMBOL, TF)
        qapp.processEvents()
        assert calls["n"] == 1
        assert win._rt_hold_acquired is False

        win._open_popout()
        qapp.processEvents()
        popout = win._popouts[0]
        assert popout._hold_acquired is True
        held = session.rt_req_id
        assert held is not None
        assert session._rt_holders == 1

        win.load_chart(OTHER, TF)
        qapp.processEvents()

        assert held not in win.rt_manager.unsubscribed, "no unsubscribe for 101"
        assert held in win.rt_manager.live
        assert session._rt_holders == 1, "count equals the real holders"

        # The pop-out still renders: a routed live bar reaches its view.
        win._on_realtime_bar(
            held, NOW_TS + 1, 100.0, 100.1, 99.9, 100.0, 100.0, 100.0, 5
        )
        qapp.processEvents()
        assert popout.chart._bars
    finally:
        win.close()


# ── T8-04 / AC-D112.4: trigger B — EXHAUSTED, a deferred recovery ──────────


def test_t8_04_trigger_b_exhausted_recovery_then_ordered_release(
        monkeypatch, qapp):
    """Count 2 → 1 (no cancel) → 0 with exactly one cancel of the line."""
    win = _make_window(monkeypatch, qapp)
    try:
        session = _load_main(win, qapp)
        main_req = session.rt_req_id
        session.stream_health.mark_exhausted()
        session.stream_health.retry_attempt = MAX_RETRY_ATTEMPTS

        # The pop-out's recovery raises before a line lands: the dead line is
        # dropped (reqId None) and the main chart's hold is all that remains.
        real_subscribe = session._subscribe_rt
        state = {"raise": True}

        def _flaky_subscribe(reset_backoff=True):
            if state["raise"]:
                state["raise"] = False
                raise PacingExceeded(30.0)
            return real_subscribe(reset_backoff=reset_backoff)

        session._subscribe_rt = _flaky_subscribe

        win._open_popout()
        qapp.processEvents()
        popout = win._popouts[0]
        assert popout._hold_acquired is False
        assert session._rt_holders == 1
        assert session.rt_req_id is None

        # The pop-out retry lands: one fresh subscribe and the second hold.
        popout._retry_rt_subscribe()
        qapp.processEvents()
        assert popout._hold_acquired is True
        assert session._rt_holders == 2
        shared = session.rt_req_id
        assert shared is not None and shared != main_req

        before = list(win.rt_manager.unsubscribed)
        popout.close()
        qapp.processEvents()
        assert session._rt_holders == 1
        assert win.rt_manager.unsubscribed == before, "closing cancels nothing"
        assert shared in win.rt_manager.live

        win.load_chart(OTHER, TF)
        qapp.processEvents()
        assert session._rt_holders == 0
        assert win.rt_manager.unsubscribed.count(shared) == 1
    finally:
        win.close()


# ── T8-05 / AC-D112.5 + AC-D117.1: four same-symbol reloads ───────────────


def test_t8_05_four_same_symbol_reloads_one_hold_one_latch(
        monkeypatch, qapp):
    """Latch set once, count stays 1, no load adds a hold or re-subscribes."""
    win = _make_window(monkeypatch, qapp)
    try:
        session = _load_main(win, qapp)
        req_id = session.rt_req_id
        subscribed = list(win.rt_manager.subscribed)
        for _ in range(4):
            # Force the full (non-coalesced) reload path so the latch gate is
            # what refuses the re-attach, not the in-flight-wave coalesce.
            session._history_req_ids.clear()
            session._wave_plan_queue.clear()
            win.load_chart(SYMBOL, TF)
            qapp.processEvents()
            assert win._rt_hold_acquired is True
            assert session._rt_holders == 1
            assert session.rt_req_id == req_id
            assert win.rt_manager.subscribed == subscribed
    finally:
        win.close()


def test_t8_09_one_live_reqid_across_reloads(monkeypatch, qapp):
    """The same single reqId is live through four same-symbol reloads."""
    win = _make_window(monkeypatch, qapp)
    try:
        session = _load_main(win, qapp)
        req_id = session.rt_req_id
        for _ in range(4):
            session._history_req_ids.clear()
            session._wave_plan_queue.clear()
            win.load_chart(SYMBOL, TF)
            qapp.processEvents()
            assert session._rt_holders == 1
            assert session.rt_req_id == req_id
        assert win.rt_manager.live == {req_id}
        assert win.rt_manager.subscribed.count(req_id) == 1
    finally:
        win.close()


# ── T8-06 / AC-D116.1: every session retries; badge/status primary-only ────


def test_t8_06_background_sessions_retry_badge_status_primary_only(
        monkeypatch, qapp):
    """A pop-out-only and a monitored session each schedule a bounded retry."""
    win = _make_window(monkeypatch, qapp)
    try:
        _load_main(win, qapp)
        badge_before = win.stream_badge.text()
        messages: list[str] = []
        win.status_bar.showMessage = lambda msg, *a, **k: messages.append(msg)

        pop_only = win.get_or_create_session(OTHER)
        pop_only._wave_contract = object()
        pop_only.attach_view(object(), TF, sync=False)
        pop_only.ensure_rt_subscribed()
        assert pop_only._rt_holders == 1

        headless = win.get_or_create_session(THIRD)
        headless._wave_contract = object()
        win.alarm_monitor._start_monitoring(headless)
        assert headless.monitored is True
        assert headless.views == []
        assert headless._rt_holders == 1

        for session in (pop_only, headless):
            subscribes = len(win.rt_manager.subscribed)
            win._on_rt_stream_error(session, 162, "pacing violation")
            assert session.stream_health.state == StreamState.FAILED
            assert session.stream_health.retry_attempt == 1, "retry scheduled"
            assert win.stream_badge.text() == badge_before, "badge primary-only"
            assert messages == [], "no status line for a background session"

            # Fire the bounded retry by hand (it is state/transport-gated).
            win._retry_session_rt(session)
            assert len(win.rt_manager.subscribed) == subscribes + 1
            assert session.stream_health.state == StreamState.AWAITING_FIRST_BAR
    finally:
        win.close()


# ── T8-07 / AC-D116.2: FAILED recovers on a new holder attach ─────────────


def test_t8_07_failed_stream_recovers_on_new_holder(monkeypatch, qapp):
    """One fresh subscribe with a budget reset; the new reqId is returned."""
    win = _make_window(monkeypatch, qapp)
    try:
        session = win.get_or_create_session(SYMBOL)
        session._wave_contract = object()
        old_req = session.ensure_rt_subscribed()
        session.stream_health.mark_failed(162, "pacing violation")
        session.stream_health.retry_attempt = 3
        subscribes = len(win.rt_manager.subscribed)

        new_req = session.ensure_rt_subscribed()

        assert len(win.rt_manager.subscribed) == subscribes + 1
        assert new_req is not None and new_req != old_req
        assert session.rt_req_id == new_req
        assert old_req in win.rt_manager.unsubscribed
        assert session.stream_health.state == StreamState.AWAITING_FIRST_BAR
        assert session.stream_health.retry_attempt == 0, "budget reset"
        assert session._rt_holders == 2
    finally:
        win.close()


# ── T8-08 / AC-D116.3: the coalesced reload recovers, nothing else ────────


def test_t8_08_coalesced_reload_recovers_without_cancel_or_replan(
        monkeypatch, qapp):
    """A terminal stream with no live reqId is recovered by the reload."""
    win = _make_window(monkeypatch, qapp)
    try:
        session = _load_main(win, qapp)
        assert session._history_req_ids, "the wave must be in flight to coalesce"

        session._unsubscribe_rt()
        session.stream_health.mark_exhausted()
        assert session.rt_req_id is None

        requests = {"n": 0}
        win.md_manager.req_historical_data = (
            lambda *a, **k: requests.__setitem__("n", requests["n"] + 1) or 9999
        )
        cancels: list[bool] = []
        session._cancel_history_requests = lambda: cancels.append(True)

        subscribes = len(win.rt_manager.subscribed)
        win.load_chart(SYMBOL, TF)
        qapp.processEvents()

        assert len(win.rt_manager.subscribed) == subscribes + 1, (
            "a subscribe is attempted"
        )
        assert requests["n"] == 0, "no wave request"
        assert cancels == [], "nothing cancelled"
        assert session.rt_req_id is not None
        assert session._rt_holders == 1, "the reload adds no hold"
    finally:
        win.close()


# ── T8-10 / AC-D117.2: close the pop-out, then switch the main away ────────


def test_t8_10_popout_close_then_switch_releases_both_lines(
        monkeypatch, qapp):
    """Count reaches 0 once; one bar cancel and one tick cancel."""
    win = _make_window(monkeypatch, qapp)
    try:
        session = _load_main(win, qapp)
        bar_req = session.rt_req_id
        tick_req = session.tick_req_id
        assert tick_req is not None

        win._open_popout()
        qapp.processEvents()
        assert session._rt_holders == 2

        win._popouts[0].close()
        qapp.processEvents()
        assert session._rt_holders == 1
        assert session.tick_req_id == tick_req, "the bar hold still leases it"
        assert bar_req not in win.rt_manager.unsubscribed
        assert tick_req not in win._tick_cancels

        win.load_chart(OTHER, TF)
        qapp.processEvents()

        assert session._rt_holders == 0
        assert win.rt_manager.unsubscribed.count(bar_req) == 1
        assert win._tick_cancels.count(tick_req) == 1
        assert session.tick_req_id is None
    finally:
        win.close()


# ── T8-11 / AC-D117.3: the monitor is one owner ────────────────────────────


def test_t8_11_headless_monitor_is_one_owner(monkeypatch, qapp):
    """Monitoring acquires exactly one hold and releases exactly one."""
    win = _make_window(monkeypatch, qapp)
    try:
        for _ in range(2):  # no per-load drift across repeated start/stop
            session = win.get_or_create_session(SYMBOL)
            session._wave_contract = object()
            assert session._rt_holders == 0
            assert session.views == []

            win.alarm_monitor._start_monitoring(session)
            assert session.monitored is True
            assert session.views == []
            assert session._rt_holders == 1, "+1 on start"

            win.alarm_monitor._stop_monitoring(session)
            assert session._rt_holders == 0, "-1 on stop"
    finally:
        win.close()
