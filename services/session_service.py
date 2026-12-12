"""Pure service for RTH/ETH session band computation.

Computes pre-market 04:00-09:30 ET, post-market 16:00-20:00 ET and overnight
20:00-04:00 ET (next day) intervals intersected with the loaded data range.
DST-aware via ZoneInfo.
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta
from typing import List, Dict

from services.backfill_service import bar_period_seconds
from services.time_collapse_service import is_daily_or_coarser

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    from backports.zoneinfo import ZoneInfo  # type: ignore

_LOG = logging.getLogger(__name__)

_EASTERN = ZoneInfo("America/New_York")


def _et_date(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, tz=_EASTERN)


def _et_midnight(date_obj) -> datetime:
    return datetime(date_obj.year, date_obj.month, date_obj.day, tzinfo=_EASTERN)


def _ts_at_et(date_obj, hour: int, minute: int = 0) -> int:
    dt = datetime(date_obj.year, date_obj.month, date_obj.day, hour, minute, tzinfo=_EASTERN)
    return int(dt.timestamp())


def session_bands(bars, timeframe: str) -> List[Dict]:
    """Return session bands for the loaded bars.

    Args:
        bars: list of Bar with .ts
        timeframe: timeframe string (e.g. "5 mins", "1 day")

    Returns:
        list of dicts {kind: "pre"|"post"|"overnight", start_ts: int,
        end_ts: int} where pre is 04:00-09:30 ET, post is 16:00-20:00 ET and
        overnight is [20:00 ET on D, 04:00 ET on D+1) (attributed to the ET
        date it starts), each clipped to ``[t_min, t_max + one bar period]``
        of the bars (D129 — the newest bar's own span is shaded).

        Returns [] for daily-and-coarser timeframes (S-P8-4) or bars empty.
    """
    if is_daily_or_coarser(timeframe):
        return []
    if not bars:
        return []
    # Q-54: validate the required ``ts`` field at the boundary. Rows with a
    # missing or non-numeric timestamp are skipped (counted in one concise
    # warning) instead of empty-listing the whole range on the first bad row.
    ts_values: List[float] = []
    bad = 0
    for b in bars:
        ts = getattr(b, "ts", None)
        if (
            isinstance(ts, bool)
            or not isinstance(ts, (int, float))
            or (isinstance(ts, float) and not math.isfinite(ts))
        ):
            bad += 1
            continue
        ts_values.append(ts)
    if bad:
        _LOG.warning(
            "session_bands: skipping %d bar(s) with missing/invalid ts (%s)",
            bad,
            timeframe,
        )
    if not ts_values:
        return []
    # Determine range
    t_min = min(ts_values)
    t_max = max(ts_values)
    # D129: the clip ceiling is the newest bar's own span. The newest bar's
    # interval ends one bar period after its ``ts``, so every window is
    # clipped to ``[t_min, t_max + bar_period]`` for all three kinds; the
    # half-open windows keep a zero-width clip empty (the ``e > s`` gate
    # below), so a load whose newest bar ends exactly at a window's start
    # still emits nothing for that window. ``bar_period_seconds`` is the one
    # timeframe-period authority (AP-P33-8).
    clip_end = t_max + bar_period_seconds(timeframe)

    start_date = _et_date(t_min).date()
    end_date = _et_date(t_max).date()

    bands: List[Dict] = []
    # Start one ET day early so the first loaded day's [00:00, 04:00)
    # overnight tail is emitted. The previous day's pre/post windows all end
    # by 20:00, before t_min, so they clip to zero length and are dropped.
    cur = start_date - timedelta(days=1)
    while cur <= end_date:
        pre_start = _ts_at_et(cur, 4, 0)
        pre_end = _ts_at_et(cur, 9, 30)
        post_start = _ts_at_et(cur, 16, 0)
        post_end = _ts_at_et(cur, 20, 0)
        overnight_start = _ts_at_et(cur, 20, 0)
        overnight_end = _ts_at_et(cur + timedelta(days=1), 4, 0)

        # Pre band intersect [t_min, t_max + bar_period]
        s = max(pre_start, t_min)
        e = min(pre_end, clip_end)
        # Only include if interval has positive length (end > start)
        # If t_max exactly equals pre_end, interval length zero -> exclude? But spec says pre is [04:00,09:30) so 09:30 not included.
        # We keep strict >; test for clipping will check no band extends outside.
        if e > s:
            bands.append({"kind": "pre", "start_ts": s, "end_ts": e})
        s = max(post_start, t_min)
        e = min(post_end, clip_end)
        if e > s:
            bands.append({"kind": "post", "start_ts": s, "end_ts": e})
        # Overnight band [20:00 D, 04:00 D+1) intersect [t_min, clip_end]; the
        # D+1 endpoint comes from the date through _ts_at_et (never seconds).
        s = max(overnight_start, t_min)
        e = min(overnight_end, clip_end)
        if e > s:
            bands.append({"kind": "overnight", "start_ts": s, "end_ts": e})

        cur += timedelta(days=1)

    # Sort by start
    bands.sort(key=lambda b: b["start_ts"])
    return bands


def session_bands_for_range(t_min: int, t_max: int, timeframe: str) -> List[Dict]:
    """Helper taking explicit range."""
    if is_daily_or_coarser(timeframe):
        return []
    if t_max < t_min:
        return []
    # fake bars
    class _Fake:
        def __init__(self, ts):
            self.ts = ts
    return session_bands([_Fake(t_min), _Fake(t_max)], timeframe)
