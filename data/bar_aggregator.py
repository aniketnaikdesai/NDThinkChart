from dataclasses import dataclass, field
from datetime import datetime, timedelta
import math
from typing import Callable, Dict, List, Optional
from data.models import Bar

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - Python < 3.9 fallback
    from backports.zoneinfo import ZoneInfo  # type: ignore

_EASTERN = ZoneInfo("America/New_York")

# Seconds per timeframe
TIMEFRAME_SECONDS: Dict[str, int] = {
    "5 secs":  5,
    "1 min":   60,
    "5 mins":  300,
    "15 mins": 900,
    "30 mins": 1800,
    "1 hour":  3600,
    "4 hours": 14400,
    "1 day":   86400,
    # S-P8-2 nominal keys for fixed-seconds consumers only (A115). These are
    # never used for weekly/monthly bucketing — weeks anchor to Monday 00:00
    # ET and months to the calendar-month boundary (see below).
    "1 week":  604800,
    "1 month": 2592000,
}


@dataclass
class _AggState:
    """Accumulator for one open candle."""
    symbol: str
    timeframe: str
    period_start: int       # unix ts of the open of this candle
    open: float
    high: float
    low: float
    close: float
    volume: float
    # S-P25-1/S-P25-3: the earliest bar folded into this candle. Written as
    # the pushed ``ts`` at the one place a state is created (``push``), and
    # as ``period_start`` when the candle was adopted from a rendered period
    # row — so ``covering_since`` answers "is the period's head in here?".
    first_ts: int = 0
    # P31 (D106/S-P31-1): True only while this candle's ``open`` was
    # synthesised by a tick and no bar has confirmed it yet. The first bar
    # into the state takes ``open`` and clears the flag; an adopted period
    # base is created with it False so its ``open`` outranks a 5-second bar.
    open_from_tick: bool = False


# D27.8: timeframes whose aggregation anchors to America/New_York wall time
# instead of the UTC-epoch grid. IBKR's historical daily series is ET
# session days, so the live forming bar must ts-match ET midnight (a UTC
# floor would split the ET session across two "daily" bars). The 4-hour
# grid is 00/04/08/12/16/20 ET.
#
# Spike note: IBKR's own 4h anchor could not be verified (no live TWS;
# docs inconclusive). Implemented per D27.8's ET prescription; revisit if
# live comparison shows a phase mismatch against IBKR's 4h history.
_ET_ANCHORED_TIMEFRAMES = frozenset({"1 day", "4 hours"})


def _et_period_start(ts: int, seconds: int) -> int:
    """Floor ts to the period grid anchored at America/New_York midnight."""
    et_midnight = int(
        datetime.fromtimestamp(ts, tz=_EASTERN)
        .replace(hour=0, minute=0, second=0, microsecond=0)
        .timestamp()
    )
    return et_midnight + ((ts - et_midnight) // seconds) * seconds


def _period_start(
    ts: int, seconds: int, timeframe: Optional[str] = None
) -> int:
    """Floor ts down to the nearest period boundary.

    ``timeframe`` selects the anchor: "1 day"/"4 hours" floor in
    America/New_York wall time (D27.8); everything else uses the
    UTC-epoch grid (unchanged).
    """
    if timeframe in _ET_ANCHORED_TIMEFRAMES:
        return _et_period_start(ts, seconds)
    return (ts // seconds) * seconds


# S-P8-2: calendar-anchored bucketing for the two coarse timeframes. Weeks
# and months are calendar concepts — a fixed-seconds grid would drift month
# ends (R94: 28–31-day months, February) — so these helpers sit BESIDE the
# existing fixed-seconds grid above, which is left byte-untouched.
def week_bucket_start(ts: int) -> int:
    """Start of the weekly bucket containing ``ts``: Monday 00:00 ET."""
    et = datetime.fromtimestamp(ts, tz=_EASTERN)
    monday = (et - timedelta(days=et.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return int(monday.timestamp())


def month_bucket_start(ts: int) -> int:
    """Start of the monthly bucket containing ``ts``: month boundary ET."""
    et = datetime.fromtimestamp(ts, tz=_EASTERN)
    first = et.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return int(first.timestamp())


_CALENDAR_BUCKETED_TIMEFRAMES = frozenset({"1 week", "1 month"})


def _bucket_start(
    ts: int, seconds: int, timeframe: Optional[str] = None
) -> int:
    """Period start for any timeframe: calendar buckets for week/month,
    the existing fixed-seconds grid (``_period_start``) otherwise."""
    if timeframe in _CALENDAR_BUCKETED_TIMEFRAMES:
        if timeframe == "1 week":
            return week_bucket_start(ts)
        return month_bucket_start(ts)
    return _period_start(ts, seconds, timeframe)


class BarAggregator:
    """
    Rolls incoming IBKR 5-second real-time bars into any wider timeframe.

    Usage:
        agg = BarAggregator("AAPL", "5 mins", on_bar_update=my_callback)
        agg.push(ts, open, high, low, close, volume)

    Callbacks:
        on_bar_update(bar, is_new_candle)
            bar          – the current (possibly still open) Bar
            is_new_candle – True when the previous period just closed
    """

    def __init__(
        self,
        symbol: str,
        timeframe: str,
        on_bar_update: Optional[Callable[[Bar, bool], None]] = None,
        bar_span_seconds: int = 5,
    ):
        self.symbol = symbol
        self.timeframe = timeframe
        self._period_seconds = TIMEFRAME_SECONDS.get(timeframe, 300)
        self._on_bar_update = on_bar_update
        # P31 (D106/S-P31-1): the realtime bar span the tick ordering rule
        # compares against (``RT_BAR_SECONDS`` in production). One source —
        # no other module hardcodes the span.
        self.bar_span_seconds = int(bar_span_seconds)
        self._state: Optional[_AggState] = None
        self._last_pushed_ts: Optional[int] = None
        # P31 (D106): the bar-only watermark. It is the end of the last
        # applied bar's span; a tick at or after it may apply, one inside it
        # is bar-owned and ignored. Kept separate from ``_last_pushed_ts``
        # and from ``_last_tick_ts`` so neither source can make the other
        # look stale.
        self._last_bar_span_end: Optional[int] = None
        # P31 (D106): the last applied tick's time. Separate from the bar
        # watermark; written only by ``push_tick``.
        self._last_tick_ts: Optional[int] = None
        # P31 (D106/S-P31-1/RC-1): the bucket the aggregator just closed, one
        # slot. A late bar for the bucket that lost the boundary race is
        # applied to this state and emitted for its own row instead of being
        # dropped. Set on a rollover (from a bar or a tick), cleared by a bar
        # for the open bucket and by adopt/drop_period_base.
        self._closing: Optional[_AggState] = None
        # S-P25-1: True while ``_state`` came from ``adopt_period_base`` (a
        # rendered period row) rather than from live/prime pushes. Only such
        # a state may be dropped by ``drop_period_base``.
        self._state_from_base: bool = False

    def period_start(self, ts: int) -> int:
        """Start of the candle period containing ``ts`` (D27.9 priming)."""
        return _bucket_start(ts, self._period_seconds, self.timeframe)

    @property
    def covering_since(self) -> int:
        """The earliest bar folded into the open candle (``first_ts``).

        ``0`` when no candle is open. A base-backed candle reports its
        ``period_start`` (the rendered row already covers the period's head);
        a live/primed candle reports the first ``ts`` it folded in.
        """
        if self._state is None:
            return 0
        return int(self._state.first_ts)

    @property
    def has_period_base(self) -> bool:
        """True when the open candle was adopted from a rendered period row."""
        return self._state is not None and self._state_from_base

    def adopt_period_base(self, bar) -> None:
        """Seed the open candle from one rendered calendar-period row.

        S-P25-1: the ``1 week`` / ``1 month`` forming candle is IBKR's own
        aggregation of the open period — the row the chart already renders.
        Adoption **replaces** the state (it never adds to it, so a base can
        never double-count bars the row already covers), records
        ``first_ts = period_start`` (a base covers the head by construction)
        and deliberately leaves ``_last_pushed_ts`` untouched: a base's data
        is older than the next live tick and arrival is oldest-first, so the
        duplicate-bar guard still rejects a redelivered bar (already counted
        by the base or by the state it replaced) while a genuinely newer
        tick merges.
        """
        ps = _bucket_start(int(bar.ts), self._period_seconds, self.timeframe)
        self._state = _AggState(
            symbol=self.symbol,
            timeframe=self.timeframe,
            period_start=ps,
            open=float(bar.open),
            high=float(bar.high),
            low=float(bar.low),
            close=float(bar.close),
            volume=float(bar.volume),
            first_ts=ps,
        )
        self._state_from_base = True
        # P31: a rendered period row is not a stream — there is no closed
        # bucket to complete. Only adopt/drop and a bar for the open bucket
        # null the retained slot; a rollover keeps it.
        self._closing = None

    def drop_period_base(self) -> None:
        """Clear a base-derived state that no longer matches this period.

        Only a state adopted from a rendered row is dropped; a candle built
        by live/prime pushes is left alone. ``_last_pushed_ts`` is untouched
        (the replay guard outlives any adoption).
        """
        if self._state is not None and self._state_from_base:
            self._state = None
            self._state_from_base = False
            self._closing = None

    def push(self, ts: int, o: float, h: float, l: float, c: float, vol: float):
        """Feed one 5-second bar from IBKR into the aggregator.

        Deduplication guard: if the same timestamp has already been pushed
        (e.g. after a reconnect replay), the bar is skipped.

        P31 (D106/S-P31-1): the bucket a bar belongs to is classified three
        ways, not two. ``ps == state.period_start`` merges into the open
        candle. ``ps > state.period_start`` rolls. ``ps < state.period_start``
        is the period-boundary case: a tick opened the next bucket a fraction
        of a second before this bar (which belongs to the bucket that just
        closed) was published. The closed bucket is retained in ``_closing``
        and this bar completes **that** row and is emitted for it with
        ``is_new=False`` — the bar is never dropped, because that would
        shorten every candle by its final five seconds whenever the tick
        line wins the race. A bar for any older bucket with no retained state
        is ignored: there is no row to correct. The open candle is never
        rolled backwards.
        """
        if self._last_pushed_ts is not None and ts <= self._last_pushed_ts:
            return  # skip duplicate / stale bar from replay
        ps = _bucket_start(ts, self._period_seconds, self.timeframe)
        is_new = False
        emit_state: Optional[_AggState]

        if self._state is None:
            is_new = True
            self._state = _AggState(
                symbol=self.symbol,
                timeframe=self.timeframe,
                period_start=ps,
                open=o, high=h, low=l, close=c, volume=vol,
                # S-P25-1: the one place a first bar's ts exists.
                first_ts=ts,
            )
            self._state_from_base = False
            emit_state = self._state
        elif ps == self._state.period_start:
            # Still within the same candle — merge. The bar owns ``open``
            # only when the candle's open came from a tick (and only then);
            # an adopted period base's open always outranks a 5-second bar.
            if self._state.open_from_tick:
                self._state.open = o
                self._state.open_from_tick = False
            self._state.high = max(self._state.high, h)
            self._state.low = min(self._state.low, l)
            self._state.close = c
            self._state.volume += vol
            # An ordered stream: a bar for the open bucket proves no older
            # bar can still arrive, so the retained slot is done.
            self._closing = None
            emit_state = self._state
        elif ps > self._state.period_start:
            # New candle period — retain the bucket just closed so a late
            # bar for it can still complete its own row (RC-1).
            self._closing = self._state
            is_new = True
            self._state = _AggState(
                symbol=self.symbol,
                timeframe=self.timeframe,
                period_start=ps,
                open=o, high=h, low=l, close=c, volume=vol,
                first_ts=ts,
            )
            self._state_from_base = False
            emit_state = self._state
        else:
            # ps < self._state.period_start — the period-boundary case.
            if (self._closing is not None
                    and ps == self._closing.period_start):
                # Complete the bucket that just closed: widen, move close,
                # add volume exactly once. ``open`` is untouched — that
                # bucket already has bars.
                self._closing.high = max(self._closing.high, h)
                self._closing.low = min(self._closing.low, l)
                self._closing.close = c
                self._closing.volume += vol
                emit_state = self._closing
            else:
                # No retained state for that bucket: there is no row to
                # correct (a bar older than the retained one is a no-op).
                return

        if self._on_bar_update:
            bar = Bar(
                symbol=emit_state.symbol,
                timeframe=emit_state.timeframe,
                ts=emit_state.period_start,
                open=emit_state.open,
                high=emit_state.high,
                low=emit_state.low,
                close=emit_state.close,
                volume=emit_state.volume,
            )
            self._on_bar_update(bar, is_new)
        # P31 (D106): the span this bar closed, and the bar-only replay
        # guard. Both are written only here (after the callback); a tick
        # touches neither.
        self._last_bar_span_end = ts + self.bar_span_seconds
        self._last_pushed_ts = ts

    def push_tick(self, trade_ts: int,
                  price: float) -> tuple[Optional[Bar], bool]:
        """Apply one trade print to the forming candle (D105/D106).

        **Identity:** a candle is one row per
        ``(symbol, timeframe, period_start)``. A tick never creates a second
        observation of a span and never moves ``period_start`` backwards.

        **Ordering:** a tick is applied only if its time is at or after the
        end of the last applied bar's span (``_last_bar_span_end``) and not
        older than the last applied tick (``_last_tick_ts``). The two
        watermarks are separate: this method writes only ``_last_tick_ts``
        and ``push`` writes only ``_last_pushed_ts`` — a shared watermark
        would make the arriving bar look like a replay and drop it (D106
        rule 6).

        **Ownership:** the bar owns ``open`` once the bucket has a bar, owns
        ``volume`` (the only source of it) and owns ``close`` at the instant
        it is applied. A tick sets ``close``, extends ``high``/``low`` and
        sets ``open`` only when it opens the bucket. An adopted week/month
        base is mutated in place, never replaced.

        Returns ``(bar, is_new)`` where ``bar`` is ``None`` for a stale tick
        (a bar-owned span, older than the last applied tick, or an older
        bucket) and ``is_new`` is True only when the tick opened a bucket.
        """
        try:
            price = float(price)
        except (TypeError, ValueError):
            return (None, False)
        if not math.isfinite(price) or price <= 0:
            return (None, False)
        ts = int(trade_ts)
        if (self._last_bar_span_end is not None
                and ts < self._last_bar_span_end):
            return (None, False)  # a bar owns that span
        if self._last_tick_ts is not None and ts < self._last_tick_ts:
            return (None, False)  # older than the last applied tick
        ps = _bucket_start(ts, self._period_seconds, self.timeframe)
        if self._state is not None and ps < self._state.period_start:
            # A tick never rolls the candle backwards and never opens an
            # older bucket — the late bar for a closed bucket is a *bar*
            # event, never a tick event.
            return (None, False)
        is_new = False
        if self._state is None or ps > self._state.period_start:
            # Retain the bucket the tick is closing so a late bar for it can
            # still complete its own row.
            self._closing = self._state
            self._state = _AggState(
                symbol=self.symbol,
                timeframe=self.timeframe,
                period_start=ps,
                open=price, high=price, low=price, close=price,
                volume=0.0,
                first_ts=ts,
                open_from_tick=True,
            )
            self._state_from_base = False
            is_new = True
        else:
            # Refine the forming candle: never ``open``, ``volume`` or
            # ``period_start``; never clear an adopted base (R199).
            self._state.high = max(self._state.high, price)
            self._state.low = min(self._state.low, price)
            self._state.close = price
        self._last_tick_ts = ts
        return (self.current_bar(), is_new)

    def current_bar(self) -> Optional[Bar]:
        if self._state is None:
            return None
        return Bar(
            symbol=self._state.symbol,
            timeframe=self._state.timeframe,
            ts=self._state.period_start,
            open=self._state.open,
            high=self._state.high,
            low=self._state.low,
            close=self._state.close,
            volume=self._state.volume,
        )
