"""services/alarm_monitor.py — headless alarm monitor (D25).

The AlarmMonitor owns headless TickerSessions for symbols that have active
alarms but no open view. A headless session is an ordinary TickerSession with
``views == 0`` and ``monitored == True``:

- one ``reqRealTimeBars`` (5-sec) subscription, refcounted like any session,
- a ``BarAggregator("1 min")`` fed by the 5-sec pushes,
- alarm evaluation on every aggregated 1-min bar (DEC-2: event-driven, not
  polled),
- ``prev_price`` seeded from ``BarCache.get_bars(symbol, "1 min")`` last close;
  if no cache, the first tick seeds with NO evaluation (no phantom trigger
  when starting beyond the level — depends on D27.1),
- ZERO historical requests.

Reconciliation triggers: (re)connect, alarm CRUD, alarm rearm, alarm trigger,
session attach (a view opens → the session is no longer headless), session
detach (last view closes → may become headless).

Pacing guardrail: symbols are subscribed most-recently-active first; if the
pacing budget is exhausted, a warning names the symbols left unmonitored.
"""

from __future__ import annotations

import logging
import time

from PyQt6.QtCore import QTimer

from data.alarm_store import AlarmStore
from data.bar_cache import BarCache
from ibkr.pacing import PacingExceeded

_LOG = logging.getLogger(__name__)


class AlarmMonitor:
    """Owns headless alarm-monitoring sessions. Wired to the MainWindow
    session registry; the window calls :meth:`reconcile` on the triggers
    listed above."""

    def __init__(self, host):
        # host: MainWindow (duck-typed) — get_or_create_session(),
        # _sessions, _teardown_session(), status_bar.
        self._host = host
        # D40/P29: outage state. _outage_start maps symbol → the epoch its
        # unmonitored interval began — one interval per symbol, whatever
        # the drop's classification (gap accounting). _outage_active means
        # "a drop interrupted a live session since the last resume"; it is
        # set ONLY by begin_outage() and cleared ONLY by resume_all(), and
        # it gates the resume re-seed. _paused is the TWS-gone pause flag
        # new headless monitors check in _start_monitoring.
        self._paused: bool = False
        self._outage_start: dict[str, float] = {}
        self._outage_active: bool = False

    # ── Reconciliation ──────────────────────────────────────────────

    def reconcile(self) -> None:
        """Ensure exactly the symbols with active alarms are monitored.

        - Symbols with active alarms and no session → create a monitored
          headless session (1 min aggregator, RT subscribe, no history).
        - Symbols with no active alarms whose session is headless+monitored
          → release the monitor (teardown if orphaned).
        - Sessions with views are never touched (their views drive them).
        - D39.4: active ``volume_burst`` alarms on indices (SPX/NDX/...)
          are evaluated on their proxy tape's session (SPX→ES front-month
          via D36's resolver) — indices have no tape. The proxy session is
          ensured (headless if needed) and the burst alarms are attached
          via ``set_proxy_alarms``; they toast under the index's symbol.
        """
        wanted = set(AlarmStore.symbols_with_active_alarms())
        # D39.4: partition index burst alarms onto their proxy tapes.
        proxy_map = self._proxy_targets(wanted)
        for proxy_root in proxy_map:
            wanted.add(proxy_root)
        # A symbol whose active alarms are ALL proxied away (e.g. SPX with
        # only a burst alarm) needs no session of its own — indices have no
        # tape, so subscribing one would just burn a request.
        proxied_ids = {a.id for alarms in proxy_map.values() for a in alarms}
        for symbol in list(wanted):
            if symbol in proxy_map:
                continue  # proxy tape: wanted for its index alarms, not its own
            if not any(
                a.active and not a.triggered and a.id not in proxied_ids
                for a in AlarmStore.load(symbol)
            ):
                wanted.discard(symbol)
        # Most-recently-active first: order by latest alarm created_at.
        wanted = self._order_by_recency(wanted)

        for symbol in wanted:
            session = self._host.get_or_create_session(symbol)
            # D39.4: attach proxy burst alarms whether or not the session
            # has views — evaluation is per-push either way.
            session.set_proxy_alarms(proxy_map.get(symbol, []))
            if session.views:
                # Has views: not headless; ensure it's not marked monitored
                # (a view opening on a monitored session promotes it).
                session.monitored = False
                continue
            if not session.monitored:
                self._start_monitoring(session)

        # Release monitors for symbols that no longer want them.
        for symbol, session in list(self._host._sessions.items()):
            if (
                session.monitored
                and not session.views
                and symbol not in wanted
            ):
                session.set_proxy_alarms([])
                self._stop_monitoring(session)

    def _proxy_targets(self, wanted: set[str]) -> dict[str, list]:
        """D39.4: map proxy-tape roots to the index burst alarms they serve.

        Only active, untriggered ``volume_burst`` alarms whose symbol is an
        index in ``INDEX_PROXY`` (or whose ``params["proxy"]`` names a tape)
        are rerouted; price alarms stay with their own symbol.
        """
        from ibkr.contracts import INDEX_PROXY

        proxy_map: dict[str, list] = {}
        for symbol in wanted:
            for alarm in AlarmStore.load(symbol):
                if alarm.kind != "volume_burst":
                    continue
                if not alarm.active or alarm.triggered:
                    continue
                proxy = (alarm.params.get("proxy")
                         or INDEX_PROXY.get(alarm.symbol.upper()))
                if not proxy:
                    continue
                proxy_root = proxy.upper()
                if proxy_root == alarm.symbol.upper():
                    continue
                proxy_map.setdefault(proxy_root, []).append(alarm)
        return proxy_map

    def _order_by_recency(self, symbols: set[str]) -> list[str]:
        """Most-recently-active first (pacing guardrail)."""
        from data.db import db

        recency: dict[str, int] = {}
        for symbol in symbols:
            cur = db.conn.execute(
                "SELECT MAX(created_at) FROM alarms "
                "WHERE symbol=? AND active=1 AND triggered=0",
                (symbol,),
            )
            row = cur.fetchone()
            recency[symbol] = row[0] or 0
        return sorted(symbols, key=lambda s: recency[s], reverse=True)

    # ── D40: TWS-gone pause / resume ────────────────────────────────

    @property
    def is_paused(self) -> bool:
        """D40: True while TWS is gone and monitoring is paused."""
        return self._paused

    def _session_has_live_alarms(self, session) -> bool:
        """True when the session carries any active, untriggered alarm.

        Own alarms come from the store; D39.4 proxy burst alarms ride
        ``session._proxy_alarms`` (e.g. SPX on the ES tape) and must
        pause with the tape.
        """
        for alarm in AlarmStore.load(session.symbol):
            if alarm.active and not alarm.triggered:
                return True
        for alarm in getattr(session, "_proxy_alarms", []) or []:
            if alarm.active and not alarm.triggered:
                return True
        return False

    def begin_outage(self) -> None:
        """Record the start of every alarmed symbol's unmonitored interval.

        Called on every transport drop, before the drop is classified.
        A drop with no session is **not** an outage: on an ordinary
        launch no session exists before the first handshake, so a failed
        or pre-handshake attempt on an "app started before TWS" launch
        arms nothing, and the first successful handshake keeps its
        1 min-cache seed (AR-P29-9).
        """
        if not self._host._sessions:
            return
        self._outage_active = True
        now = time.time()
        for symbol, session in list(self._host._sessions.items()):
            if self._session_has_live_alarms(session):
                self._outage_start.setdefault(symbol, now)

    def pause_all(self) -> None:
        """D40.2: TWS is gone — pause evaluation for every alarmed symbol.

        Records the unmonitored interval in the same per-symbol ledger
        ``begin_outage`` writes (``setdefault`` no-ops where the drop
        already recorded it; it covers alarms created mid-pause) and sets
        the per-session ``monitoring_paused`` flag that the evaluation
        path checks: no evaluation, no triggers, no phantom risk while
        paused. Sessions keep their subscriptions bookkeeping; the D27
        replay re-issues them on resume. The pause flags are TWS-gone
        only: this method does **not** set ``_outage_active`` — a pause
        with no recorded drop cannot arm a re-seed.
        """
        now = time.time()
        self._paused = True
        count = 0
        for symbol, session in list(self._host._sessions.items()):
            if not self._session_has_live_alarms(session):
                continue
            self._outage_start.setdefault(symbol, now)
            session.monitoring_paused = True
            count += 1
        _LOG.info(
            "AlarmMonitor: TWS gone — paused %d symbol(s)", count
        )

    def resume_all(self) -> list[tuple[str, float, float]]:
        """TWS is back — clear outage flags and return the intervals.

        Called on every reconnect. A reconnect that follows an outage
        re-seeds every session (first tick seeds, no evaluation —
        AC-D25.3) and the unmonitored interval is reported; a first
        connect follows no outage and changes no baseline. Returns
        ``[(symbol, start, end)]`` for the gap report. The re-seed covers
        reconcile-created sessions too; the caller runs ``reconcile()``
        first.
        """
        resuming_from_outage = self._outage_active
        now = time.time()
        gaps = [(s, t0, now) for s, t0 in self._outage_start.items()]
        self._outage_start.clear()
        self._paused = False
        self._outage_active = False
        for session in list(self._host._sessions.values()):
            session.monitoring_paused = False
            if resuming_from_outage:
                # AC-D25.3/AC-D98.1: first tick seeds, no evaluation —
                # only when the session survived an outage, so a first
                # connect keeps D25.2's 1 min-cache seed.
                session.last_chart_price = None
            # D40: finish subscribes that were staged while TWS was gone
            # (reconcile skips these sessions as already monitored).
            if getattr(session, "_monitor_subscribe_pending", False):
                session._monitor_subscribe_pending = False
                try:
                    session.ensure_rt_subscribed()
                except PacingExceeded as e:
                    _LOG.warning(
                        "AlarmMonitor: pacing-limited on resume, %s "
                        "left unmonitored (retry in %.0fs)",
                        session.symbol,
                        e.wait_seconds,
                    )
                    QTimer.singleShot(
                        int(e.wait_seconds * 1000),
                        lambda s=session: self._retry_monitor_subscribe(s),
                    )
        if gaps:
            _LOG.info(
                "AlarmMonitor: resumed — %d symbol(s) were paused",
                len(gaps),
            )
        return gaps

    @staticmethod
    def format_gap_report(gaps: list[tuple[str, float, float]]) -> str:
        """D40.3: human-readable gap accounting for the status bar.

        ``"ES, NQ unmonitored 22:14–09:40"``. Symbols sharing one
        interval are grouped; differing intervals are listed per
        symbol. Times are local HH:MM.
        """
        def _hm(ts: float) -> str:
            return time.strftime("%H:%M", time.localtime(ts))

        by_interval: dict[tuple[str, str], list[str]] = {}
        for symbol, start, end in gaps:
            by_interval.setdefault((_hm(start), _hm(end)), []).append(symbol)
        parts = [
            f"{', '.join(sorted(syms))} unmonitored {s}–{e}"
            for (s, e), syms in sorted(by_interval.items())
        ]
        return "; ".join(parts)

    # ── Headless session lifecycle ──────────────────────────────────

    def _start_monitoring(self, session) -> None:
        """Begin headless monitoring: 1 min aggregator, seeded price, RT sub."""
        session.monitored = True
        if self._paused:
            # D40: an alarm created while TWS is gone (or any monitor
            # reconcile during the pause) must not evaluate and cannot
            # subscribe yet — stage everything else and mark the
            # subscribe pending; resume_all() finishes it on the way
            # back up (reconcile would otherwise skip this session as
            # already monitored, stranding it with no RT feed).
            self._outage_start.setdefault(session.symbol, time.time())
            session.monitoring_paused = True
            session.last_chart_price = None
            session.aggregator_for("1 min")
            session.reload_alarms()
            session._monitor_subscribe_pending = True
            _LOG.info(
                "AlarmMonitor: %s monitor staged during TWS pause — "
                "subscribe deferred to resume",
                session.symbol,
            )
            return
        # Seed prev_price from the 1 min cache; else first-tick seed (no eval).
        cached = BarCache.get_bars(session.symbol, "1 min")
        if cached:
            session.last_chart_price = cached[-1].close
            _LOG.info(
                "AlarmMonitor: %s seeded at %.4f from 1 min cache",
                session.symbol,
                cached[-1].close,
            )
        else:
            session.last_chart_price = None
            _LOG.info(
                "AlarmMonitor: %s no 1 min cache; first tick seeds (no eval)",
                session.symbol,
            )
        # The 1 min aggregator is created on demand by the RT path.
        session.aggregator_for("1 min")
        # Alarms are already on the session (prepare_load/reload_alarms);
        # ensure they're fresh.
        session.reload_alarms()
        try:
            session.ensure_rt_subscribed()
        except PacingExceeded as e:
            # Pacing guardrail: warn naming the unmonitored symbol, and
            # schedule the retry — nothing else re-attempts this subscribe
            # (no timer sits behind "the next reconcile").
            _LOG.warning(
                "AlarmMonitor: pacing-limited, %s left unmonitored "
                "(retry in %.0fs)",
                session.symbol,
                e.wait_seconds,
            )
            try:
                self._host.status_bar.showMessage(
                    f"Alarm monitor pacing-limited: {session.symbol} "
                    f"unmonitored, retrying…",
                    15000,
                )
            except Exception:
                pass
            # Stay marked monitored so the retry (and any later reconcile)
            # picks the subscribe back up.
            QTimer.singleShot(
                int(e.wait_seconds * 1000),
                lambda: self._retry_monitor_subscribe(session),
            )
            return

    def _retry_monitor_subscribe(self, session) -> None:
        """Pacing-deferred retry for a headless monitor subscribe.

        Skips if the session stopped being headless+monitored while the
        retry was pending (a view opened, or reconcile released it).
        """
        if not session.monitored or session.views:
            return
        try:
            session.ensure_rt_subscribed()
        except PacingExceeded as e:
            QTimer.singleShot(
                int(e.wait_seconds * 1000),
                lambda: self._retry_monitor_subscribe(session),
            )
        _LOG.info("AlarmMonitor: monitoring %s (headless 1 min)", session.symbol)

    def _stop_monitoring(self, session) -> None:
        """Release a headless monitor; teardown if fully orphaned."""
        session.monitored = False
        session.release_rt()
        if not session.views:
            self._host._teardown_session(session.symbol)
        _LOG.info("AlarmMonitor: stopped monitoring %s", session.symbol)

    # ── Event hooks (called by the host) ────────────────────────────

    def on_alarm_changed(self) -> None:
        """Alarm CRUD / rearm / trigger → reconcile."""
        self.reconcile()

    def on_session_attached(self, session) -> None:
        """A view opened on the session → it's no longer headless."""
        if session.monitored and session.views:
            # Promote: the view now drives the session; keep the RT sub
            # (refcounted) but clear the monitored flag so reconcile won't
            # tear it down when alarms go quiet.
            session.monitored = False
            self.reconcile()

    def on_session_detached(self, session) -> None:
        """Last view closed → may become a headless monitor."""
        self.reconcile()
