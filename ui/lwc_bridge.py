"""ui/lwc_bridge.py — batched self-healing QWebChannel bridge (P6-04, D47.4).

Transport for the offline LWC host (`ui/lwc_host.py`). Python emits one
versioned envelope per crossing — ``{"v": 1, "ops": [...]}`` — where every
data op carries column arrays (never scalars, never row objects)::

    {"op": "set_bars",   "series": "candles", "cols": {"ts": [...],
     "open": [...], "high": [...], "low": [...], "close": [...]}})
    {"op": "update_bar", "series": "candles", "cols": {"ts": [t],
     "open": [o], "high": [h], "low": [l], "close": [c]}}   (length-1 columns)
    {"op": "set_volume", "series": "volume",  "cols": {"ts": [...],
     "value": [...]}})
    {"op": "clear",      "series": "<name>"}                (no cols)

JS receives timestamps and prices only — no formatted strings, no trading
logic (renderer boundary: nothing under ``ibkr/``, no DB/store, no service
or order surface is touched from here).

Behaviour:

* **queue-until-ready** — ops accepted before the page is ready are logged
  and queued for the backpressure counters; a page-ready transition discards
  the staging buffers and delivers the full log once, because the log already
  contains them. The log is the single full-state source; a transition
  delivers each accepted op at most once; a queued op is subsumed by the log,
  never emitted beside it. Readiness is the **page's** word (Q-19/S3d):
  ``chart.js`` calls the ``pageReady()`` slot after its QWebChannel
  subscription exists, because ``loadFinished`` fires before that
  subscription and a replay from there had no listener.
* **two payloads per crossing** — ``opsEmitted(dict)`` for Python consumers
  and ``opsJson(str)`` for the page (Q-19/S3c: a dict reaches a JS slot as a
  Python ``repr``, not JSON). The JSON is compact and ``allow_nan=False``.
* **~33 ms live coalesce** — consecutive ``update_bar`` ops for the same
  (series, ts) merge with last-tick-wins while the coalesce window is open,
  so a tick storm crosses at most once per window. ``flush()`` is explicit
  (tests drive it); a ``QTimer`` single-shot is armed as well whenever a Qt
  event loop exists, so production never waits on a manual flush.
* **replay after ``renderProcessTerminated``** — the full op log (every op
  ever accepted, in order) is re-emitted exactly once per page-ready
  transition (recovery included); the JS side applies it idempotently, so
  the re-rendered series has no duplicated or lost bars.
* **backpressure counters from day one** — ``counters()`` reports received /
  queued / coalesced / emitted / emissions / replays / queue-depth-max.
* **whitespace placeholders** — a candle/volume column may hold ``None`` in a
  value slot (never in ``ts``). A candle row is a whitespace point exactly
  when ``open`` or ``close`` is ``None``
  (:func:`_candle_row_is_whitespace`), and a
  volume row when ``value`` is ``None``. It occupies one index slot so a
  within-session hole renders as empty space (AC-D21.4.4), and it is not a
  bar on either side (S-P25-6): the Python reconstruction never writes it and
  removes that ``ts`` when an ``update_bar`` names it, and
  ``chart_assets/lwc/chart.js`` sends ``{time}`` only to the series — never a
  null-valued point.
* **arrival-ordered emission** — every staged op carries a monotonic
  sequence; ``flush`` emits data ops in that order, keeps only the last full
  replace (``set_bars`` / ``set_volume`` / ``clear``) per series and drops
  that series' older ops, then appends the non-series directives
  (``set_visible_range``, ``set_partial``) after the rows. ``_op_log`` and
  every replay keep every accepted op that a later replace has not
  superseded, in arrival order: per series one replace entry (the newest)
  plus the live entries that followed it, with last-wins per ``(series,
  ts)`` inside that run (P31/S-P31-6).

**Page → Python messages (Q-20).** Every call below is a ``pyqtSlot`` whose
single argument is a JSON string — the mirror of :attr:`opsJson`, so no
dict/``repr`` ambiguity exists in either direction. Each slot re-emits a
``page*`` signal; ``ui/lwc_view.py`` maps them onto the pre-D47
``DrawingController`` / ``AlarmController`` signals and its own
``zoom_refused`` / ``key_pressed``:

============================ ============================ =======================
page call                    payload keys                 bridge signal
============================ ============================ =======================
``pageReady()``              —                            (replay)
``focusReleased()``          —                            ``pageFocusReleased``
``drawingCommitted()``       kind, points/price, color    ``pageDrawingCommitted``
``drawingUpdated()``         id, payload, color           ``pageDrawingUpdated``
``drawingDeleted()``         id                           ``pageDrawingDeleted``
``selectionChanged()``       id (``null``/``-1`` clears)  ``pageSelectionChanged``
``alarmCreated()``           price                        ``pageAlarmCreated``
``alarmMoved()``             id, price                    ``pageAlarmMoved``
``alarmDeleted()``           id                           ``pageAlarmDeleted``
``zoomRefused()``            trigger                      ``pageZoomRefused``
``keyPressed()``             key                          ``pageKeyPressed``
``viewportReport()``         range, following             ``pageViewportReport``
============================ ============================ =======================

Mirroring convention follows ``ibkr/bridge.py::IBBridge`` (Qt signals on a
``QObject``); the op-application math mirrors ``chart_assets/lwc/envelope.js``
(``apply_ops_to_bars`` here == ``mergeRows`` there).
"""

import json
import math

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot, QTimer, QCoreApplication

#: Envelope version pinned for this wave. The JS side rejects anything else.
ENVELOPE_VERSION = 1

#: Live-tick coalesce window (ms). One crossing per window per forming bar.
COALESCE_MS = 33

#: Ops eligible for last-tick-wins merging inside the coalesce window.
LIVE_OPS = frozenset({"update_bar"})

#: Series the bridge knows. Anything else is rejected at the boundary.
KNOWN_SERIES = frozenset({"candles", "volume"})

#: Non-bar channels carried on their own ``channelOpsJson`` envelopes
#: (Q-31). Each channel is an independent replace-all log: bars stay on the
#: pinned ``opsJson`` transport, everything else crosses here.
CHANNELS = ("studies", "interaction", "alarms", "drawings", "overlays")

_CANDLE_COLS = ("ts", "open", "high", "low", "close")
_VOLUME_COLS = ("ts", "value")

#: Data ops that replace a whole series. S-P25-5's supersession rule keeps
#: only the last one staged per series in a window and drops that series'
#: ops with a smaller sequence.
_REPLACE_OPS = frozenset({"set_bars", "set_volume", "clear"})

#: Non-series directives. They annotate or frame the chart and always ride
#: after the data rows, in their own arrival order.
_DIRECTIVE_OPS = frozenset({"set_visible_range", "set_partial"})


def _check_op_shape(op) -> None:
    """Raise ``ValueError`` when ``op`` is not a well-formed column-array op."""
    if not isinstance(op, dict):
        raise ValueError(f"op must be a dict, got {type(op).__name__}")
    kind = op.get("op")
    series = op.get("series")
    if not isinstance(kind, str) or not kind:
        raise ValueError("op['op'] must be a non-empty string")
    if kind == "set_visible_range":
        # S-P18-3 (D57.2): the fresh-frame directive rides the bar
        # envelope after the rows in the existing range-op wire shape
        # (``viewport_restore_op``) — no series, no cols. Accepted here
        # so ``send_ops`` stages rows + frame in one envelope; the page's
        # ``applyOps`` lifts the frame out before the series application.
        range_ = op.get("range")
        if not isinstance(range_, dict):
            raise ValueError("op['range'] must be a dict")
        try:
            from_ = float(range_.get("from"))
            to = float(range_.get("to"))
        except (TypeError, ValueError):
            raise ValueError("op['range'] from/to must be numbers")
        if not (math.isfinite(from_) and math.isfinite(to)):
            raise ValueError("op['range'] from/to must be finite")
        return
    if kind == "set_partial":
        # S-P25-2 (D67.2): the partial-marker directive rides the bar
        # envelope beside the fresh frame — it annotates one candle, so it
        # carries no ``series``/``cols``. Accepted here so ``send_ops``
        # stages rows + marker in one envelope; the page's ``applyOps``
        # lifts it before the series application and
        # ``apply_ops_to_bars`` ignores it.
        if "series" in op:
            raise ValueError("set_partial must not carry series")
        if "cols" in op:
            raise ValueError("set_partial must not carry cols")
        ts = op.get("ts")
        if not isinstance(ts, int) or isinstance(ts, bool):
            raise ValueError("op['ts'] must be an integer")
        if not isinstance(op.get("partial"), bool):
            raise ValueError("op['partial'] must be a boolean")
        return
    if not isinstance(series, str) or not series:
        raise ValueError("op['series'] must be a non-empty string")
    if kind == "clear":
        if "cols" in op:
            raise ValueError("clear must not carry cols")
        return
    if series not in KNOWN_SERIES:
        raise ValueError(f"unknown series: {series!r}")
    if kind not in ("set_bars", "set_volume", "update_bar"):
        raise ValueError(f"unknown op: {kind!r}")
    want = _CANDLE_COLS if series == "candles" else _VOLUME_COLS
    cols = op.get("cols")
    if not isinstance(cols, dict):
        raise ValueError("op['cols'] must be a dict of column arrays")
    if sorted(cols) != sorted(want):
        raise ValueError(f"cols must be exactly {list(want)}")
    n = None
    for name in want:
        col = cols[name]
        if not isinstance(col, list):
            raise ValueError(f"cols[{name!r}] must be a list (column array)")
        if n is None:
            n = len(col)
        elif len(col) != n:
            raise ValueError("column arrays must share one length")
    if kind == "update_bar" and n != 1:
        raise ValueError("update_bar must carry single-element columns")
    # Q-20 whitespace placeholders: a *value* slot may be ``None`` (that row
    # renders as ``{time}`` only — a hole, AC-D21.4.4); a ``ts`` slot never
    # may. The series times are real UTC epoch seconds, ascending and unique.
    if any(t is None for t in cols["ts"]):
        raise ValueError("ts columns must carry real times, never None")


def candles_set_op(bars) -> dict:
    """Build a ``set_bars`` op for the candle series from Bar-like objects.

    Each bar needs ``ts``/``open``/``high``/``low``/``close`` (the ``Bar``
    value shape from ``data/bar_cache.py``).
    """
    rows = list(bars)
    return {
        "op": "set_bars",
        "series": "candles",
        "cols": {
            "ts": [b.ts for b in rows],
            "open": [b.open for b in rows],
            "high": [b.high for b in rows],
            "low": [b.low for b in rows],
            "close": [b.close for b in rows],
        },
    }


def candle_update_op(bar) -> dict:
    """Build a single-tick ``update_bar`` op (length-1 column arrays)."""
    return {
        "op": "update_bar",
        "series": "candles",
        "cols": {
            "ts": [bar.ts],
            "open": [bar.open],
            "high": [bar.high],
            "low": [bar.low],
            "close": [bar.close],
        },
    }


def volume_set_op(bars) -> dict:
    """Build a ``set_volume`` op from Bar-like objects (``ts``/``volume``)."""
    rows = list(bars)
    return {
        "op": "set_volume",
        "series": "volume",
        "cols": {
            "ts": [b.ts for b in rows],
            "value": [b.volume for b in rows],
        },
    }


def _candle_row_is_whitespace(o, c) -> bool:
    """The ONE candle whitespace predicate (S-P25-6, D70).

    A candle row is a whitespace placeholder — not a bar (Q-20) — exactly
    when ``open`` or ``close`` is ``None``. Both reconstruction branches in
    :func:`apply_ops_to_bars` test this one function, and the page states the
    same predicate exactly once
    (``chart_assets/lwc/envelope.js::isWhitespaceRow``, which ``mergeRows``
    and ``chart.js`` share), so the two sides cannot drift apart. The
    stricter reading is deliberate: a placeholder nulls all four value slots
    together, and a row missing either end cannot be a bar. This function is
    the only place the candle rule is stated in Python — the branches must
    call it, never compare a column themselves.
    """
    return o is None or c is None


def apply_ops_to_bars(ops) -> list:
    """Reconstruct the candle series from an op list (replay-identity check).

    ``set_bars`` replaces, ``update_bar`` upserts by ``ts``, ``clear`` empties
    (volume ops are ignored — this is the candle-series reconstruction).

    **One whitespace rule for both branches (S-P25-6).**
    :func:`_candle_row_is_whitespace` is the predicate: a candle row is
    whitespace when ``open`` or ``close`` is ``None``. The ``set_bars`` branch
    skips such a row; an ``update_bar`` naming that ``ts`` removes any
    existing row for it and writes nothing.
    The two branches therefore agree with each other and with the page's bar
    series (``chart_assets/lwc/envelope.js``'s ``mergeRows`` and
    ``window.lwSnapshot()``), so the reconstruction equals what the chart
    renders.

    Directive ops carry no series and no bar data — the map/viewport
    directive ``set_visible_range`` and the marker directive
    ``set_partial`` — so they are skipped explicitly and the reconstruction is
    unchanged by their presence. The result is ``[(ts, open, high, low,
    close)]`` sorted by ``ts`` with no duplicates. Mirrors ``mergeRows`` in
    ``chart_assets/lwc/envelope.js``.
    """
    by_ts: dict = {}
    for op in ops or []:
        if not isinstance(op, dict):
            continue
        kind = op.get("op")
        # S-P25-2: directives annotate or frame the chart; they never name a
        # series, so they contribute no bar to the reconstruction.
        if kind in _DIRECTIVE_OPS:
            continue
        if op.get("series") != "candles":
            continue
        if kind == "clear":
            by_ts = {}
        elif kind == "set_bars":
            cols = op["cols"]
            by_ts = {}
            for ts, o, h, lo, c in zip(
                cols["ts"], cols["open"], cols["high"],
                cols["low"], cols["close"],
            ):
                if _candle_row_is_whitespace(o, c):
                    continue
                by_ts[ts] = (ts, o, h, lo, c)
        elif kind == "update_bar":
            cols = op["cols"]
            ts = cols["ts"][0]
            if _candle_row_is_whitespace(cols["open"][0], cols["close"][0]):
                # S-P25-6: a whitespace update is not a bar — it removes the
                # time it names (never a no-op write of a null-valued row).
                by_ts.pop(ts, None)
                continue
            by_ts[ts] = (ts, cols["open"][0], cols["high"][0],
                         cols["low"][0], cols["close"][0])
    return [by_ts[ts] for ts in sorted(by_ts)]


class LwBridge(QObject):
    """Batched ``QWebChannel`` transport: ``send_ops`` + ``replay_log``.

    State: ``_op_log`` is the replay source — per series the newest replace
    plus the live ``update_bar`` entries that followed it, with last-wins
    per ``(series, ts)`` inside that run — and ``_live_log_index`` maps
    ``series -> ts -> _op_log slot`` for the live rule (P31/S-P31-6).

    Signals mirror the ``IBBridge`` convention (``ibkr/bridge.py``): the Qt
    side subscribes, the transport decides *when* to cross.
    """

    #: Emitted once per crossing with the full ``{"v": 1, "ops": [...]}`` dict.
    #: Python consumers keep this shape. A JS slot connected to it receives a
    #: Python ``repr`` string (``"{'v': 1, ...}"``), which is **not** JSON —
    #: that is why the page subscribes to :attr:`opsJson` instead.
    opsEmitted = pyqtSignal(dict)
    #: The same envelope as compact JSON (Q-19/S3c). Emitted beside every
    #: ``opsEmitted`` crossing (flush + replay); ``allow_nan=False`` makes a
    #: non-finite price fail loudly here rather than silently in the page.
    #: Measured 33k-bar replay on this machine (2026-10-26): **1,411,535 bytes
    #: / 13.4 ms** in ``json.dumps`` (13.6 ms for the whole
    #: ``handle_page_ready`` replay) — no chunking or ``runJavaScript``
    #: fallback is needed at that size.
    opsJson = pyqtSignal(str)
    #: One non-bar channel envelope as compact JSON (Q-31):
    #: ``{"v": 1, "channel": <name>, "ops": [...]}``. Emitted beside every
    #: accepted channel crossing (immediate while ready, on replay after a
    #: page-ready/recovery). ``allow_nan=False`` fails loudly here.
    channelOpsJson = pyqtSignal(str)
    #: Emitted after a render-process recovery replay (count of ops replayed).
    replayFinished = pyqtSignal(int)
    #: Page → Python focus hand-back (Q-19/S3e): the page's ``focusReleased()``
    #: pyqtSlot below re-emits this so the view's ``handle_focus_released``
    #: (and its ``focusRoundTrip`` controller signal) runs. A signal cannot
    #: share the slot's name, hence the distinct spelling.
    pageFocusReleased = pyqtSignal()
    #: Page → Python message channels (Q-20): one signal per ``pyqtSlot``
    #: below. The payload is the parsed JSON object the page sent; the view
    #: maps it onto the pre-D47 controller signal (see the module table).
    pageDrawingCommitted = pyqtSignal(dict)
    pageDrawingUpdated = pyqtSignal(dict)
    pageDrawingDeleted = pyqtSignal(dict)
    pageSelectionChanged = pyqtSignal(dict)
    pageAlarmCreated = pyqtSignal(dict)
    pageAlarmMoved = pyqtSignal(dict)
    pageAlarmDeleted = pyqtSignal(dict)
    pageZoomRefused = pyqtSignal(dict)
    pageKeyPressed = pyqtSignal(dict)
    #: D101: a restored chart-control button was pressed in the page.
    #: Payload ``{"control": <id>, "value": <bool|null>}`` — an input event,
    #: not state: it is never logged and never replayed.
    pageControlPressed = pyqtSignal(dict)
    #: S-P11-5: throttled page → Python visible-range report (gesture-end +
    #: post-update only, AP-P11-3). Payload ``{"range": {"from", "to"},
    #: "following"}`` — the freshest report wins at save time (AR-P11-2).
    pageViewportReport = pyqtSignal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ready = False
        self._op_log: list = []     # accepted ops a later replace has not superseded
        # S-P31-6: series -> ts -> slot in ``_op_log`` for the live rule.
        # Rebuilt from the survivors after a replace drops its series.
        self._live_log_index: dict[str, dict[int, int]] = {}
        self._queued: list = []     # accepted while not ready (order kept)
        self._outbox: list = []     # staged non-live ops: [(seq, op)]
        self._live_buf: dict = {}   # (series, ts) -> (seq, update_bar op)
        self._seq = 0               # monotonic arrival stamp, one per op
        self._counters = {
            "received": 0,
            "queued": 0,
            "coalesced": 0,
            "emitted": 0,
            "emissions": 0,
            "replays": 0,
            "queue_depth_max": 0,
            "channel_received": 0,
            "channel_emitted": 0,
            "channel_replays": 0,
        }
        # Q-31: per-channel op logs (replay source) and the not-ready queue.
        # Kept separate from the bar `_op_log`/`_queued`/`_stage`: the bar
        # validators only accept candles/volume column ops.
        self._channel_logs: dict = {name: [] for name in CHANNELS}
        self._channel_queue: list = []  # [(channel, ops)] while not ready
        self._timer: QTimer | None = None

    # ── readiness / queue-until-ready ──────────────────────────────────

    @property
    def is_ready(self) -> bool:
        return self._ready

    def set_ready(self, ready: bool) -> None:
        """Mark the page ready (or not).

        A readiness **transition** is :meth:`handle_page_ready`'s job: it
        replays the log, which is the single delivery source. This method
        emits nothing — it only sets the flag.
        """
        self._ready = bool(ready)

    # ── send path ──────────────────────────────────────────────────────

    def send_ops(self, ops: list) -> None:
        """Accept ``ops``: log always, queue while not ready, else stage."""
        ops = list(ops or [])
        for op in ops:
            _check_op_shape(op)
        for op in ops:
            self._log_append(op)
        self._counters["received"] += len(ops)
        if not self._ready:
            self._queued.extend(ops)
            self._counters["queued"] += len(ops)
            depth = len(self._queued)
            if depth > self._counters["queue_depth_max"]:
                self._counters["queue_depth_max"] = depth
            return
        self._stage(ops)

    def _log_append(self, op: dict) -> None:
        """Append one accepted op under S-P31-6's one rule.

        Per series the log holds at most ONE replace entry (the newest) plus
        the live entries that arrived after it; a replace resets its series in
        every reconstruction, so what it supersedes is dead weight. Directives
        carry no series and keep plain arrival order.
        """
        series, kind = op.get("series"), op.get("op")
        if kind in _REPLACE_OPS and isinstance(series, str):
            self._drop_series_entries(series)          # RC-13, the replace shape
        elif kind in LIVE_OPS and isinstance(series, str):
            idx = self._live_log_index.get(series, {}).get(int(op["cols"]["ts"][0]))
            if idx is not None and self._slot_matches(idx, op):
                self._op_log[idx] = op                 # last-wins per (series, ts)
                return
        self._op_log.append(op)
        if kind in LIVE_OPS and isinstance(series, str):
            self._live_log_index.setdefault(series, {})[
                int(op["cols"]["ts"][0])] = len(self._op_log) - 1

    def _drop_series_entries(self, series: str) -> None:
        """Drop every logged entry for ``series`` (a replace supersedes them).

        Mutates ``_op_log`` in place so every holder sees the truth, then
        rebuilds ``_live_log_index`` from the survivors — removing entries
        shifts every later slot, so a stale index must never be trusted.
        """
        keep = [op for op in self._op_log if op.get("series") != series]
        if len(keep) == len(self._op_log):
            return
        self._op_log[:] = keep
        self._live_log_index.clear()
        for idx, survivor in enumerate(self._op_log):
            if (survivor.get("op") in LIVE_OPS
                    and isinstance(survivor.get("series"), str)):
                self._live_log_index.setdefault(survivor["series"], {})[
                    int(survivor["cols"]["ts"][0])] = idx

    def _slot_matches(self, idx: int, op: dict) -> bool:
        """True when ``_op_log[idx]`` is the same live key as ``op``.

        The guard against a stale/shifted index: a slot that no longer holds
        the same op kind, series and first ``ts`` degrades to an append
        instead of corrupting an unrelated logged op.
        """
        if idx < 0 or idx >= len(self._op_log):
            return False
        slot = self._op_log[idx]
        if not isinstance(slot, dict):
            return False
        if slot.get("op") != op.get("op") or slot.get("series") != op.get("series"):
            return False
        try:
            return int(slot["cols"]["ts"][0]) == int(op["cols"]["ts"][0])
        except (KeyError, IndexError, TypeError, ValueError):
            return False

    def _stage(self, ops: list) -> None:
        """Stamp each accepted op with its arrival sequence and buffer it.

        Live ops (``update_bar``) coalesce last-tick-wins per
        ``(series, ts)`` — the merged op keeps the newest sequence — and
        everything else waits in ``_outbox``. ``flush`` is the only reader.
        """
        for op in ops:
            self._seq += 1
            seq = self._seq
            if op["op"] in LIVE_OPS:
                key = (op["series"], op["cols"]["ts"][0])
                if key in self._live_buf:
                    self._counters["coalesced"] += 1
                self._live_buf[key] = (seq, op)
            else:
                self._outbox.append((seq, op))
        self._arm_timer()

    def _arm_timer(self) -> None:
        """Arm the ~33 ms coalesce flush when a Qt event loop exists.

        Headless/test contexts without an application simply accumulate until
        ``flush()`` is called explicitly — nothing is emitted from here.
        """
        if QCoreApplication.instance() is None:
            return
        if self._timer is None:
            self._timer = QTimer(self)
            self._timer.setSingleShot(True)
            self._timer.setInterval(COALESCE_MS)
            self._timer.timeout.connect(self.flush)
        if not self._timer.isActive():
            self._timer.start()

    def flush(self):
        """Cross one envelope now; returns it (``None`` when nothing staged).

        S-P25-5 (D69): the two buffers are one arrival-ordered stream, not
        an arbitrary concatenation. Every op was stamped by :meth:`_stage`;
        the emitted envelope is built in three steps:

        1. per series, keep only its **last** full replace (``set_bars`` /
           ``set_volume`` / ``clear``) and drop that series' ops with a
           smaller sequence — so a replace supersedes an older update for
           the same series, while an update that arrived *after* the replace
           still applies;
        2. emit the surviving data ops in ascending sequence (arrival order);
        3. append the non-series directives (``set_visible_range``,
           ``set_partial``) in their own arrival order, after the rows
           (P18's frame-after-rows rule is preserved by kind).

        ``_op_log`` — and therefore every replay — is untouched here: the
        log's own rule (S-P31-6) keeps, per series, the newest replace plus
        the live entries that followed it, with last-wins per ``(series,
        ts)`` inside that run.
        """
        staged = list(self._outbox)
        staged.extend(self._live_buf.values())
        self._outbox.clear()
        self._live_buf.clear()
        if not staged:
            return None
        # `staged` holds (seq, op); a dict key of 0 is impossible because the
        # counter starts at 1.
        staged.sort(key=lambda item: item[0])
        last_replace: dict = {}
        for seq, op in staged:
            kind = op.get("op")
            if kind in _REPLACE_OPS:
                last_replace[op.get("series")] = seq
        data_ops: list = []
        directives: list = []
        for seq, op in staged:
            if op.get("op") in _DIRECTIVE_OPS:
                directives.append(op)
                continue
            cutoff = last_replace.get(op.get("series"))
            if cutoff is not None and seq < cutoff:
                continue  # superseded by a later full replace of its series
            data_ops.append(op)
        ops = data_ops + directives
        if not ops:
            return None
        env = {"v": ENVELOPE_VERSION, "ops": ops}
        self._emit(env)
        self._counters["emitted"] += len(ops)
        self._counters["emissions"] += 1
        return env

    def _emit(self, env: dict) -> None:
        """Emit one envelope on both channels (dict + compact JSON string).

        Centralised so the flush crossing and the replay crossing can never
        diverge: ``opsJson`` is emitted beside every ``opsEmitted`` (Q-19/S3c).
        ``allow_nan=False`` turns a NaN/inf into a ``ValueError`` here — loud
        at the boundary — instead of producing text the page's envelope check
        silently rejects.
        """
        payload = json.dumps(env, separators=(",", ":"), allow_nan=False)
        self.opsEmitted.emit(env)
        self.opsJson.emit(payload)

    # ── non-bar channels (Q-31) ────────────────────────────────────────

    def send_channel(self, channel: str, ops: list) -> None:
        """Accept ``ops`` for one non-bar channel.

        Every op is logged per channel (the replay source, replace-all by
        contract), queued in order while the page is not ready, and emitted
        immediately once it is. Unknown channels and non-dict ops raise at
        this boundary; a non-finite number raises inside ``json.dumps``
        (``allow_nan=False``) before anything is emitted. Bars keep their
        own :meth:`send_ops` path — these ops never touch it.
        """
        if channel not in CHANNELS:
            raise ValueError(f"unknown channel: {channel!r}")
        batch = list(ops or [])
        for op in batch:
            if not isinstance(op, dict):
                raise ValueError(
                    f"channel op must be a dict, got {type(op).__name__}")
        if not batch:
            return
        # Encode eagerly so a NaN/inf fails here even while queued, not on
        # the replay path later.
        self._encode_channel(channel, batch)
        self._channel_logs[channel].extend(batch)
        self._counters["channel_received"] += len(batch)
        if not self._ready:
            self._channel_queue.append((channel, batch))
            return
        self._emit_channel(channel, batch)

    @staticmethod
    def _encode_channel(channel: str, ops: list) -> str:
        """Serialize one channel envelope (raises on NaN/inf or bad shapes)."""
        return json.dumps(
            {"v": ENVELOPE_VERSION, "channel": channel, "ops": list(ops)},
            separators=(",", ":"), allow_nan=False)

    def _emit_channel(self, channel: str, ops: list) -> dict:
        """Emit one channel envelope and count the ops carried."""
        payload = self._encode_channel(channel, ops)
        env = {"v": ENVELOPE_VERSION, "channel": channel,
               "ops": list(ops)}
        self.channelOpsJson.emit(payload)
        self._counters["channel_emitted"] += len(ops)
        return env

    # ── page → Python slots (Q-19/S3d/S3e) ─────────────────────────────

    @pyqtSlot()
    def pageReady(self) -> None:
        """The page's QWebChannel half is subscribed; replay the full log now.

        ``QWebEngineView.loadFinished`` fires before ``QWebChannel``'s JS
        setup completes, so replaying from :meth:`_on_load_finished` raced an
        absent listener and the bars never reached the page (S3d). Readiness
        is the page's word: ``chart_assets/lwc/chart.js`` calls this slot
        *after* connecting :attr:`opsJson` and before anything else.

        Idempotent in the same way :meth:`handle_page_ready` is — a second
        call replays the same log again, which the page applies idempotently.
        """
        self.handle_page_ready()

    @pyqtSlot()
    def focusReleased(self) -> None:
        """JS slot: the page's Esc blur hands focus back to the Qt chain."""
        self.pageFocusReleased.emit()

    # ── page → Python message slots (Q-20) ────────────────────────────
    #
    # One slot per message name the page calls (``chart.js`` keyboard,
    # ``interaction.js`` controls/refusals, ``primitives.js`` drawing commits,
    # ``alarms.js`` alarm edits). Each payload is a JSON string — the mirror
    # of :attr:`opsJson` — parsed here so no ``QVariantMap``/``repr`` ambiguity
    # exists. The names are the JS call names; the signals carry a ``page``
    # prefix because a Qt signal and a slot cannot share one name.

    @staticmethod
    def _payload(raw) -> dict:
        """Decode one page message payload (``{}`` on anything unusable)."""
        text = raw if isinstance(raw, str) else ""
        if not text.strip():
            return {}
        try:
            value = json.loads(text)
        except (TypeError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}

    @pyqtSlot(str)
    def drawingCommitted(self, payload: str = "") -> None:
        """JS slot: a drawing gesture finished in the page."""
        self.pageDrawingCommitted.emit(self._payload(payload))

    @pyqtSlot(str)
    def drawingUpdated(self, payload: str = "") -> None:
        """JS slot: an existing drawing's geometry/colour was edited."""
        self.pageDrawingUpdated.emit(self._payload(payload))

    @pyqtSlot(str)
    def drawingDeleted(self, payload: str = "") -> None:
        """JS slot: a drawing was deleted in the page."""
        self.pageDrawingDeleted.emit(self._payload(payload))

    @pyqtSlot(str)
    def selectionChanged(self, payload: str = "") -> None:
        """JS slot: the page's selected drawing changed (``null`` clears)."""
        self.pageSelectionChanged.emit(self._payload(payload))

    @pyqtSlot(str)
    def alarmCreated(self, payload: str = "") -> None:
        """JS slot: an alarm was placed on the page's price axis."""
        self.pageAlarmCreated.emit(self._payload(payload))

    @pyqtSlot(str)
    def alarmMoved(self, payload: str = "") -> None:
        """JS slot: an alarm line was dragged to a new price."""
        self.pageAlarmMoved.emit(self._payload(payload))

    @pyqtSlot(str)
    def alarmDeleted(self, payload: str = "") -> None:
        """JS slot: an alarm line was deleted in the page."""
        self.pageAlarmDeleted.emit(self._payload(payload))

    @pyqtSlot(str)
    def zoomRefused(self, payload: str = "") -> None:
        """JS slot: the page's router refused a zoom (TR-9)."""
        self.pageZoomRefused.emit(self._payload(payload))

    @pyqtSlot(str)
    def keyPressed(self, payload: str = "") -> None:
        """JS slot: a chart keyboard gesture the page handled."""
        self.pageKeyPressed.emit(self._payload(payload))

    @pyqtSlot(str)
    def controlPressed(self, payload: str = "") -> None:
        """JS slot: a restored chart-control button was pressed (D101).

        Payload ``{"control": <id>, "value": <bool|null>}`` — one JSON
        string, the mirror of every other Q-20 slot. Nothing is returned
        to the page: the answer is the interaction channel's router op.
        """
        self.pageControlPressed.emit(self._payload(payload))

    @pyqtSlot(str)
    def viewportReport(self, payload: str = "") -> None:
        """JS slot: throttled visible-range report (gesture-end/post-update).

        S-P11-5 (AP-P11-3): the only new page → Python traffic this phase;
        the view's ``report_viewport`` sink keeps the freshest report for the
        switch-away save (AR-P11-2).
        """
        self.pageViewportReport.emit(self._payload(payload))

    # ── recovery / replay ──────────────────────────────────────────────

    def replay_log(self) -> list:
        """Return the full op log (a copy) — the replay source of truth."""
        return [dict(op) for op in self._op_log]

    def handle_render_terminated(self) -> None:
        """``renderProcessTerminated`` hook: the renderer is gone, hold traffic.

        The page reloads, then ``handle_page_ready`` replays the full log.
        """
        self.set_ready(False)

    def handle_page_ready(self):
        """A page-ready transition is a full-log replay — nothing else.

        Every accepted op is already in ``_op_log`` (``send_ops`` logs before
        it queues or stages), so the staging buffers are discarded, not
        drained, and each op crosses exactly once per transition (DG134).
        Returns the replay envelope (``None`` when the log is empty).
        """
        self._queued.clear()
        self._outbox.clear()
        self._live_buf.clear()
        self.set_ready(True)
        # One replay per transition, counted even when the log is empty so a
        # transition is always observable in ``counters()``.
        self._counters["replays"] += 1
        bar_env = None
        if self._op_log:
            bar_env = {"v": ENVELOPE_VERSION, "ops": list(self._op_log)}
            self._emit(bar_env)
            self._counters["emitted"] += len(self._op_log)
            self._counters["emissions"] += 1
            self.replayFinished.emit(len(self._op_log))
        # Q-31: after the bar replay, replay every non-bar channel's full
        # log. These envelopes are replace-all by contract, so a repeat is
        # idempotent — the same guarantee the bar replay has.
        self._replay_channels()
        return bar_env

    def _replay_channels(self) -> None:
        """Replay every channel's full log; count one replay per channel.

        The log is the single replay source, so anything held in
        ``_channel_queue`` is already covered by it — the queue is dropped
        rather than drained, which is what keeps a page-ready transition from
        emitting the same ops twice.
        """
        self._channel_queue.clear()
        for channel in CHANNELS:
            ops = self._channel_logs.get(channel) or []
            if not ops:
                continue
            self._emit_channel(channel, ops)
            self._counters["channel_replays"] += 1

    # ── backpressure counters (instrumented from day one) ───────────────

    def counters(self) -> dict:
        """Snapshot of the backpressure counters."""
        return dict(self._counters)
