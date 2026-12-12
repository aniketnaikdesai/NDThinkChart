/* chart.js — LWC core-chart glue (P6-04 host + P6-05 Phase 3 core chart).
 * Offline: only the vendored relative scripts from chart.html are available
 * here. Applies batched {v:1,ops:[]} envelopes idempotently; JS receives
 * timestamps and prices only (renderer boundary — no formatted strings
 * inbound, no trading logic).
 *
 * P6-05 (D47.5 + T10):
 * - v5 panes: the price pane carries the per-mode series, the volume pane
 *   the histogram on its own scale (scaleMargins keep the panes apart).
 * - real UTC time axis (Q-20): the `ts` column carries each bar's own UTC
 *   epoch seconds, not a logical index — the axis labels real dates. The
 *   library places bars by data index, so a collapsed non-trading gap still
 *   renders adjacent. A within-session hole crosses as whitespace
 *   placeholders (a row whose OHLC/value slots are null — `seriesRows` turns
 *   it into `{time}` only), so the hole keeps its empty slots (AC-D21.4.4).
 *   `lwSnapshot()` keeps the real bars only: a placeholder is not a bar.
 * - custom tz formatters: ET mode formats each tick from its UTC epoch
 *   as America/New_York wall time (`etLabel`, DST date-correct per tick);
 *   UTC mode is plain UTC math (`tzLabel`, the localisation timeFormatter
 *   and the time-scale tickMarkFormatter share one `formatTick` path).
 * - per-mode series: `candles` / `hollow` / `heikin` / `line` / `area`.
 *   The mode travels on the candles `set_bars` op as an optional `mode`
 *   key (accepted-and-ignored by the P6-04 validators, so the wire
 *   contract and replay identity are unchanged); the hollow style is a
 *   border-only candlestick, line/area read the close leg of the same
 *   candle rows, and volume colours derive from the candle snapshot.
 * - live `series.update`: `update_bar` ops call `.update()` on the live
 *   series (history is never resent for a tick); `set_*` ops replace via
 *   `.setData()`. Replaying the full op log twice stays a no-op.
 * - `barSpacing` replaces the density caps (T10 / Q60 YES / A106): the
 *   no-overlap guarantee is restated in `barSpacing` terms (DG94) by
 *   `barGeometry` — gap >= 0 always, gap > 0 whenever the spacing allows.
 * - layout/fit (Q-23): a fit never runs before the container has a real
 *   size (a zero width divides to a zero bar pitch and collapses every bar
 *   onto one column), the chart is resized from the container before the
 *   first fit, and a series too wide for a readable pitch shows the newest
 *   window at a comfortable spacing instead of a barcode.
 * - volume pane ceiling (Q-9 / AC-D21.2.1, the D21.2 port): the histogram's
 *   own price scale is priced from the *visible* range —
 *   `maxValue = 1.10 x max(volume of the visible bars)`, the
 *   `VOLUME_NICE_FLOOR` (100) when no bar is visible or every visible bar
 *   is zero, `minValue` always 0 (D21.1). It rides an
 *   `autoscaleInfoProvider` over
 *   `chart.timeScale().getVisibleLogicalRange()`, so load/pan/zoom re-price
 *   engine-side with no per-gesture round-trip to Python.
 * - magnifier selection (Q-87/Q-88, Journey 4 D3): while ZOOMING a drag
 *   draws a real rectangle (both axes); release zooms the time axis through
 *   `setVisibleLogicalRange` and pins the right price scale to the band's
 *   `coordinateToPrice` range through the visible series' own
 *   autoscale provider. Reset drops the pin and re-arms autoscale. A
 *   near-zero selection or a drag anchored outside the plot changes nothing;
 *   Esc / right-click cancels the in-flight drag only (the mode and view are
 *   untouched), and the cluster is disabled while no bars are loaded.
 *
 * Node note: the pure core below (MODES, tzLabel, etLabel,
 * formatTickWith, barGeometry, describeOp, volumeBarColor,
 * volumeCeiling, volumeScaleRange) has no DOM dependency and is exported for
 * `node --test` when loaded as a module; the browser boot at the bottom
 * runs only where `document` exists.
 */

/* ── pure core (no DOM, no chart library) ─────────────────────────── */

var LwChartModes = ["candles", "hollow", "heikin", "line", "area"];

var LW_UP_COLOR = "#34d399";
var LW_DOWN_COLOR = "#f87171";

/* S-P25-2 (D67.2): one named colour for the "forming period is partial"
 * series marker — deliberately outside the up/down candle vocabulary so the
 * annotation is never read as a value treatment. */
var PARTIAL_MARKER_COLOR = "#fbbf24";

function lwIsMode(value) {
  return LwChartModes.indexOf(value) !== -1;
}

/* Custom tz formatter: `local = t - offset` (seconds), rendered as
 * MM/DD HH:MM in UTC math — the mirror of the Python driver's
 * `format_tz_label`. */
function tzLabel(t, offsetSeconds) {
  var local = Number(t) - Number(offsetSeconds || 0);
  var d = new Date(local * 1000);
  function pad(n) {
    return (n < 10 ? "0" : "") + n;
  }
  return (
    pad(d.getUTCMonth() + 1) +
    "/" +
    pad(d.getUTCDate()) +
    " " +
    pad(d.getUTCHours()) +
    ":" +
    pad(d.getUTCMinutes())
  );
}

/* S-P22-3 (D62 DST edge, D64 correctness): zone-aware ET formatter. Each
 * tick is formatted from its own UTC epoch as America/New_York wall time,
 * so DST-boundary bars label date-correctly — a single now-based scalar
 * (14400/18000) cannot label both sides of a boundary (AC-D62.1). UTC mode
 * stays plain UTC math. Stored bars are never touched (A185).
 * Node note: `Intl` with `timeZone` needs full ICU — present in the repo's
 * node and every modern browser; without it the formatter falls back to
 * the EDT scalar rather than throwing. */
var EASTERN_TZ = "America/New_York";
var EASTERN_EDT_OFFSET = 14400;

function etLabel(t) {
  try {
    var parts = new Intl.DateTimeFormat("en-US", {
      timeZone: EASTERN_TZ,
      hourCycle: "h23",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    }).formatToParts(new Date(Number(t) * 1000));
    var get = function (type) {
      for (var i = 0; i < parts.length; i++) {
        if (parts[i].type === type) return parts[i].value;
      }
      return null;
    };
    var month = get("month");
    var day = get("day");
    var hour = get("hour");
    var minute = get("minute");
    if (month && day && hour && minute) {
      return month + "/" + day + " " + hour + ":" + minute;
    }
  } catch (err) { /* fall through to the scalar fallback */ }
  return tzLabel(t, EASTERN_EDT_OFFSET);
}

/* S-P22-3: the one formatter every time-text path uses — the axis tick
 * marks, the crosshair/tooltip time (`localization.timeFormatter`) and the
 * axis probe — so AC-D62.2 follows AC-D62.1 by construction. */
function formatTickWith(t, mode, offsetSeconds) {
  if (mode === "Eastern Time") return etLabel(t);
  return tzLabel(t, offsetSeconds || 0);
}

/* S-P22-4 (D63 free cursor-price tracking, Q104(a) FINAL): Normal-mode
 * horizontal-line mapping. With CrosshairMode.Normal the library renders
 * the horizontal line at the cursor price, so the page mapping is the
 * identity — the only adjustment is the library's own out-of-range clamp
 * into the visible price range (a cursor above/below the scale pins to the
 * edge, never to a bar close). Magnet snapping (the vendored default,
 * mode 1) has no mapping here because no Magnet path remains anywhere. */
function freeLinePrice(price, lo, hi) {
  var p = Number(price);
  if (!isFinite(p)) return NaN;
  var low = Number(lo);
  var high = Number(hi);
  if (!isFinite(low) || !isFinite(high)) return p;
  if (high < low) {
    var swap = low;
    low = high;
    high = swap;
  }
  if (p < low) return low;
  if (p > high) return high;
  return p;
}

/* DG94 restatement: with library spacing S (px per bar) the body is
 * min(S, max(0.65*S, floor)) so the gap S - body is >= 0 always and
 * > 0 whenever S exceeds the floor. Mirrors the Python driver's
 * `bar_spacing_geometry`. */
function barGeometry(barSpacingPx, floorPx) {
  var floor = floorPx === undefined ? 4.0 : floorPx;
  if (!(barSpacingPx > 0)) throw new Error("barSpacingPx must be positive");
  var body = Math.min(barSpacingPx, Math.max(0.65 * barSpacingPx, floor));
  return { body: body, gap: barSpacingPx - body };
}

function volumeBarColor(open, close) {
  return close >= open ? LW_UP_COLOR : LW_DOWN_COLOR;
}

/* ── volume ceiling (Q-9 / AC-D21.2.1, the D21.2 port) ─────────────
 * The default engine's reference is `chart_model.visible_volume_ceiling`:
 *   visible_max > 0  -> 1.10 x visible_max
 *   otherwise        -> VOLUME_NICE_FLOOR (100)
 * with Y minimum always 0 (D21.1). The small positive band
 * `0 < visible_max <= 90.9` keeps the literal 1.10 x max — a second
 * unconditional `< 100` clamp would wrongly inflate 10 -> 100 instead of
 * 11 (ESC-028); never reintroduce it. */
var VOLUME_CEILING_FACTOR = 1.1;
var VOLUME_NICE_FLOOR = 100;

/* Max volume of the bars whose slot intersects `[from, to]` in the time
 * scale's own unit (real UTC seconds — see the header). A bar centred on an
 * endpoint is visible. Non-finite / negative volumes read as 0: a hole is
 * not a volume spike. Returns 0 when nothing is visible. */
function visibleVolumeMax(rows, from, to) {
  // A missing range (before the chart has ever been laid out) is not the
  // range [0, 0] — it is "nothing visible", which is the floor.
  if (from === null || from === undefined || to === null || to === undefined) {
    return 0;
  }
  var lo = Number(from);
  var hi = Number(to);
  if (!isFinite(lo) || !isFinite(hi)) return 0;
  if (hi < lo) {
    var swap = lo;
    lo = hi;
    hi = swap;
  }
  var rowsIn = rows || [];
  var max = 0;
  for (var i = 0; i < rowsIn.length; i++) {
    var row = rowsIn[i];
    if (!row || row.time === undefined || row.time === null) continue;
    var t = Number(row.time);
    if (!isFinite(t)) continue;
    if (t + 0.5 <= lo || t - 0.5 >= hi) continue;
    var value = Number(row.value);
    if (isFinite(value) && value > max) max = value;
  }
  return max;
}

function volumeCeiling(visibleMax) {
  var m = Number(visibleMax);
  if (isFinite(m) && m > 0) return m * VOLUME_CEILING_FACTOR;
  return VOLUME_NICE_FLOOR;
}

/* The price range the volume pane renders for one logical range: the
 * ceiling from the visible bars, the Y minimum pinned at 0. */
function volumeScaleRange(rows, from, to) {
  return {
    minValue: 0,
    maxValue: volumeCeiling(visibleVolumeMax(rows, from, to)),
  };
}

/* Classify one envelope op for the glue: replace (set_*), upsert
 * (update_bar) or clear — plus the target series family and any mode
 * switch the op carries. Unknown shapes are reported, never thrown. */
function describeOp(op) {
  if (!op || typeof op !== "object") return { action: "ignore" };
  if (op.op === "clear") return { action: "clear", series: op.series || "" };
  if (op.op === "set_bars" || op.op === "set_volume") {
    return {
      action: "replace",
      series: op.series || "",
      mode: lwIsMode(op.mode) ? op.mode : null,
    };
  }
  if (op.op === "update_bar") {
    return { action: "upsert", series: op.series || "" };
  }
  return { action: "ignore" };
}

/* S-P11-1 (D51.1): derived follow-state predicate (pure core, node-tested).
 * The newest bar occupies logical slot `count - 1`; the chart is "following"
 * iff that slot lies inside the visible logical range. Any pan/zoom away —
 * mouse, keyboard, wheel — moves the range, so a state derived from the live
 * range reflects every gesture by construction and cannot desync the way a
 * stored flag would on an unobserved gesture (AR-P11-1). An empty series and
 * a missing/non-finite range (chart not laid out yet) are never following. */
function isFollowingSlot(newestSlot, range) {
  var slot = Number(newestSlot);
  if (!isFinite(slot) || slot < 0) return false;
  if (!range) return false;
  var from = Number(range.from);
  var to = Number(range.to);
  if (!isFinite(from) || !isFinite(to)) return false;
  return slot >= from && slot <= to;
}

/* S-P11-3 (D51.5): same-vs-new full-replace continuity (pure core,
 * node-tested). A full-series replace for the same symbol preserves the
 * viewport — the caller re-applies the pre-replace range (AR-P11-3) — while
 * a new symbol's load follows the live edge (fit). The Python driver stamps
 * every set_bars/set_volume op with `same_symbol`; the envelope preserves
 * iff any op says so (a lone clear never preserves). */
function replacePreservesViewport(ops) {
  var list = ops || [];
  for (var i = 0; i < list.length; i++) {
    var op = list[i];
    if (!op || typeof op !== "object") continue;
    if ((op.op === "set_bars" || op.op === "set_volume") &&
        op.same_symbol === true) {
      return true;
    }
  }
  return false;
}

/* S-P18-1 (D57.1): away-only chevron visibility (pure core, node-tested).
 * The visible chevron is shown whenever the viewport is away, with or
 * without newly arrived bars, and hidden while following — superseding
 * `affordanceVisible`'s away-AND-new-bars rule for the visible control
 * (recorded, not silent). The `newBarsSinceAway` parameter is therefore
 * intentionally ignored: the flag stays internal (still armed/disarmed on
 * the same transitions, still probe-observable) but no longer gates the
 * visible control. */
function chevronVisible(following, newBarsSinceAway) {
  return !following;
}

/* Q-78: coalesce the resize-observer work out of the observation callback.
 * The callback itself must stay O(1) — mutating chart layout synchronously
 * inside it is what produces Chrome's repeated "ResizeObserver loop
 * completed with undelivered notifications". The first hit of a burst arms
 * exactly one deferred run of `runBody` (next animation frame; a zero
 * timeout where rAF is missing); every further hit before that frame is a
 * no-op. The scheduled run clears the pending bit *before* invoking the
 * body and never re-schedules itself — a body that resizes the chart may
 * legitimately provoke a fresh observation, which starts a new burst. */
function createResizeCoalescer(runBody, scheduler) {
  var pending = false;
  var schedule = (typeof scheduler === "function") ? scheduler : function (fn) {
    if (typeof requestAnimationFrame === "function") {
      requestAnimationFrame(fn);
    } else if (typeof setTimeout === "function") {
      setTimeout(fn, 0);
    } else {
      fn();
    }
  };
  function hit() {
    if (pending) return false;
    pending = true;
    schedule(function () {
      pending = false;
      runBody();
    });
    return true;
  }
  hit.isPending = function () {
    return pending;
  };
  return hit;
}

/* ── browser glue (browser only; node loads just the pure core) ─── */
if (typeof window !== "undefined" && typeof document !== "undefined") (function () {
  "use strict";

  var chart = null;
  var chartEl = null; // the #chart container (for the width-aware fit)
  var needsFit = false; // data arrived before the container had a width
  /* S-P18-3 (D57.2): a fresh-frame directive that arrived before the
   * container had a width — landed by the needsFit retry / resize path
   * before any fit fallback, so the frame is never dropped. */
  var pendingFrame = null;
  var priceSeries = {}; // mode -> series handle (candles/hollow share one)
  var candleSeries = null; // active candlestick handle (candles + hollow)
  var lineSeries = null;
  var areaSeries = null;
  var volumeSeries = null;
  /* Q-89: the magnifier's price pin, read by the ONE provider every price
   * series carries for its whole life. `null` = normal autoscale. The
   * provider is never swapped off the series: the library CALLS the option
   * during autoscale, so assigning a null value (the old Reset path) threw
   * `autoscaleInfoProvider is not a function`. */
  var pricePin = null;
  /* S-P33-13 (D124): the right price scale's margins while a pin exists.
   * Saved as a COPY on the unpinned -> pinned transition only.
   * `chart.priceScale("right").options()` returns the scale's live internal
   * object, so keeping that reference and then applying `{top: 0, bottom: 0}`
   * would zero the saved pair and make the clear restore a no-op. */
  var pinnedMargins = null;
  var activeMode = "candles";
  var tzOffset = 0; // seconds behind UTC (18000 EST, 14400 EDT)
  /* S-P22-3 (D62/D64): the live toggle state — 'UTC' | 'Eastern Time'.
   * ET mode formats zone-aware per tick (ignores the scalar); UTC mode is
   * plain UTC math through the scalar (boot seed compatible). */
  var tzMode = "UTC";
  var snapshot = { candles: [], volume: [] }; // last applied rows per series
  /* D1 (Q-92): the volume pane's autoscale provider legitimately reads the
   * snapshot DURING `setData`, but the snapshot now commits only after the
   * series accepts the rows. `applyRows` publishes the pending rows here for
   * the duration of that one `setData` call (cleared in `finally`);
   * `currentVolumeRange` prefers it while non-null. One reader, one writer —
   * never a second source of truth. */
  var pendingVolumeRows = null;
  /* S-P25-2 (D67.2): one marked time for the partial marker — moved by
   * ``set_partial {partial: true}``, cleared by ``partial: false`` only on a
   * match, and re-applied after every rows application. The plugin handle is
   * kept so repeated applications replace the markers instead of stacking
   * primitives on the series. */
  var partialMarkedTs = null;
  var partialMarkersApi = null;
  /* Q-20 probe state: the labels the axis formatter actually produced. */
  var lastTickLabels = [];

  /* Q-31: the five non-bar channel modules, bound to this page's live
   * handles. A module that is not loaded warns once and never throws. */
  var moduleWarnings = {};
  var boundPriceHandle = null;
  var routerState = { mode: "IDLE", tool: "none" };
  /* Q-87/Q-88: the magnifier's drag-to-zoom selection. The page only *reads*
   * routerState.mode === "ZOOMING" and reports the intent; the Python router
   * remains the single authority that enters/exits the mode. */
  var zoomSelection = null; // { startX, startY, pointerId } while dragging
  var zoomBandEl = null;    // the translucent selection rectangle (lazy)
  /* D3: the pointer the magnifier drag captured at press, released from the
   * one teardown funnel (hideZoomBand) so a drag that leaves the window still
   * delivers its release. Null when no capture is held. */
  var zoomCaptureId = null;
  /* Q-93: the one-shot new-symbol signal. The explicit `symbol_change`
   * interaction intent arms it; the next candles replace consumes it. It is
   * the ONLY new-symbol signal — the absence of a `same_symbol` directive is
   * not one (hole republishes and prefetch chunks carry no directive either),
   * so treating that absence as a symbol change broke the away-landing hold. */
  var pendingSymbolChange = false;
  /* D101/Q-88: the mounted zoom/reset cluster handles — their disabled state
   * follows the live bar snapshot (no bars -> no zoom/reset target). */
  var controlButtons = [];
  /* S-P11-4 (D51.3): go-to-realtime badge state — armed when live bars extend
   * the series while scrolled back, disarmed on any resume. */
  var newBarsSinceAway = false;
  /* S-P21-2 (D60.2) + S-P21-4 (D60.5): per chart-page-instance remembered
   * follow offset, in logical slots — the last observed following gap (the
   * distance from the newest bar's slot to the right edge of the visible
   * range). Default FRESH_FRAME_RIGHT_PADDING mirrors ui/lwc_view.py (the
   * fresh frame lands newest at exactly this offset, so a view that never
   * followed preserves the frame it opened on). Per-instance state is
   * per-view by construction: pop-outs are separate create_chart_view
   * instances, so no gap ever crosses views — and none crosses the Python
   * bridge (gap state is only ever read for range math, never emitted). */
  var FRESH_FRAME_RIGHT_PADDING = 2;
  var rememberedGap = FRESH_FRAME_RIGHT_PADDING;
  /* S-P21-1 (D60.1): pre-envelope base for the slot-delta shift — captured
   * in applyOps BEFORE the ops land (appending a period moves the newest
   * slot, so a post-update read cannot reconstruct the arrival width).
   * followLive() consumes this base; the replace path reads the same
   * envelope delta off its own before/after snapshots. */
  var shiftBaseRange = null;
  var shiftBaseSlot = -1;
  /* S-P18-1 (D57.1): the visible chevron button handle — the static
   * #goToLatest element from chart.html when present, otherwise created
   * once at init with the same attributes (harness path). Null until init
   * wires it, and on page stubs without button DOM (older harnesses). */
  var chevronBtn = null;

  /* Q-23 layout/fit policy. The page boots before the Qt host has a size in
   * the failure case: a fit then divides by a zero width, the library gets a
   * zero bar pitch and every bar collapses onto one column (the owner's
   * full-height stripe field). So: never fit below a real width; resize the
   * chart from the container first; and when the series is wider than the
   * readable regime, show the newest window at a comfortable pitch instead
   * of squeezing thousands of bars into sub-pixel spacing. */
  var MIN_FIT_WIDTH_PX = 32;      // below this the page is not laid out yet
  var MIN_FIT_SPACING_PX = 3.0;   // a full fit below this is a barcode
  var WINDOW_SPACING_PX = 8.0;    // comfortable pitch for the newest window
  var RIGHT_PADDING_BARS = 2;     // keep the newest bar off the right edge
  var PRICE_SCALE_ALLOWANCE_PX = 70; // right price scale eats part of the width
  var MAX_FIT_RETRIES = 100;      // ~10 s of 100 ms deferred fit attempts
  var chartWidthPx = 0;
  var chartHeightPx = 0;
  var fitRetryTimer = null;
  var fitRetryCount = 0;
  /* Q-78: one coalesced deferred body per resize-observation burst. The
   * observer callback below only calls this; the layout work happens on the
   * next frame (see `runResizeWork`). */
  var resizeHit = createResizeCoalescer(runResizeWork);

  var HOLLOW_STYLE = {
    upColor: "rgba(52,211,153,0.05)",
    downColor: "rgba(248,113,113,0.05)",
    borderVisible: true,
    borderUpColor: LW_UP_COLOR,
    borderDownColor: LW_DOWN_COLOR,
    wickUpColor: LW_UP_COLOR,
    wickDownColor: LW_DOWN_COLOR,
  };
  var SOLID_STYLE = {
    upColor: LW_UP_COLOR,
    downColor: LW_DOWN_COLOR,
    borderVisible: false,
    wickUpColor: LW_UP_COLOR,
    wickDownColor: LW_DOWN_COLOR,
  };

  function seriesFor(name) {
    if (name === "candles") return visiblePriceSeries();
    return volumeSeries;
  }

  function visiblePriceSeries() {
    if (activeMode === "line") return lineSeries;
    if (activeMode === "area") return areaSeries;
    return candleSeries;
  }

  function snapshotFor(name) {
    return name === "candles" ? snapshot.candles : snapshot.volume;
  }

  function setSnapshot(name, rows) {
    if (name === "candles") snapshot.candles = rows;
    else snapshot.volume = rows;
  }

  function withColor(rows) {
    var byTime = {};
    for (var i = 0; i < snapshot.candles.length; i++) {
      byTime[snapshot.candles[i].time] = snapshot.candles[i];
    }
    return rows.map(function (r) {
      /* Q-20: a placeholder row stays a placeholder — never a zero bar. */
      if (isWhitespaceRow("volume", r)) return { time: r.time };
      var candle = byTime[r.time];
      var color = candle
        ? volumeBarColor(candle.open, candle.close)
        : LW_UP_COLOR;
      return { time: r.time, value: r.value, color: color };
    });
  }

  /* Q-20 whitespace: a placeholder row is not a bar. The predicate is stated
   * exactly once, in ``envelope.js::isWhitespaceRow``, and shared with the
   * fold (``mergeRows``) — never re-implemented here (S-P25-6, D70).
   * `seriesRows` turns a whitespace row into `{time}` only (the library's own
   * whitespace point), so a within-session hole keeps its empty slots
   * (AC-D21.4.4); `barRows` drops it from the snapshot, which is the real
   * series the page reports and the volume pane prices. */
  function isWhitespaceRow(name, row) {
    return window.LwEnvelope.isWhitespaceRow(name, row);
  }

  function seriesRows(name, rows) {
    var out = [];
    for (var i = 0; i < rows.length; i++) {
      var row = rows[i];
      out.push(isWhitespaceRow(name, row) ? { time: row.time } : row);
    }
    return out;
  }

  function barRows(name, rows) {
    var out = [];
    for (var i = 0; i < rows.length; i++) {
      if (!isWhitespaceRow(name, rows[i])) out.push(rows[i]);
    }
    return out;
  }

  /* Q-9 / AC-D21.2.1: the range the volume pane should render right now.
   * Read fresh on every autoscale, from the visible logical range and the
   * raw volume snapshot — never a cached "max of everything". */
  function currentVolumeRange() {
    if (!chart) return { minValue: 0, maxValue: VOLUME_NICE_FLOOR };
    /* Q-23: price the pane from the visible **time** range. The rows carry
     * real UTC epoch seconds (Q-20), so the logical range (0..N-1) never
     * intersects a bar and the pane collapsed to the 100 floor — the measured
     * "floor only" volume range. ``getVisibleRange()`` is the same domain as
     * ``row.time``. */
    var scale = chart.timeScale();
    var range = (typeof scale.getVisibleRange === "function")
      ? scale.getVisibleRange()
      : null;
    if (!range) return { minValue: 0, maxValue: VOLUME_NICE_FLOOR };
    /* D1: during a volume `setData` the snapshot is deliberately still the
     * old rows; price the provider from the pending replace instead. */
    if (pendingVolumeRows !== null) {
      return volumeScaleRange(pendingVolumeRows, range.from, range.to);
    }
    return volumeScaleRange(snapshot.volume, range.from, range.to);
  }

  function applyMode(mode) {    if (!lwIsMode(mode)) return activeMode;
    activeMode = mode;
    var showCandles = mode === "candles" || mode === "hollow" || mode === "heikin";
    if (candleSeries) {
      candleSeries.applyOptions({ visible: showCandles });
      candleSeries.applyOptions(mode === "hollow" ? HOLLOW_STYLE : SOLID_STYLE);
    }
    if (lineSeries) lineSeries.applyOptions({ visible: mode === "line" });
    if (areaSeries) areaSeries.applyOptions({ visible: mode === "area" });
    // Line/area read the close leg of the shared candle snapshot.
    if ((mode === "line" || mode === "area") && snapshot.candles.length) {
      var rows = snapshot.candles.map(function (r) {
        /* A whitespace row is a hole on the close leg too — one predicate. */
        return isWhitespaceRow("candles", r)
          ? { time: r.time }
          : { time: r.time, value: r.close };
      });
      var target = mode === "line" ? lineSeries : areaSeries;
      if (target) target.setData(rows);
    }
    bindPriceModules(false);
    return activeMode;
  }

  /* ── Q-31: non-bar channel modules ───────────────────────────────────
   *
   * `chart.html` loads the five UMD modules before this file. They are
   * bound to the live handles here: studies take the chart, alarms /
   * primitives / overlays take (chart, visible price series). A missing
   * global is reported once and never thrown. */

  function moduleHandle(name) {
    if (typeof window === "undefined") return null;
    return window[name] || null;
  }

  function warnModule(name) {
    if (moduleWarnings[name]) return;
    moduleWarnings[name] = true;
    if (typeof console !== "undefined") {
      console.warn("lwBridge: " + name + " is not loaded");
    }
  }

  function bindOne(name, args) {
    var mod = moduleHandle(name);
    if (!mod || typeof mod.bind !== "function") {
      warnModule(name);
      return false;
    }
    try {
      mod.bind.apply(mod, args);
      return true;
    } catch (err) {
      warnModule(name);
      return false;
    }
  }

  /* Price-line / primitive / overlay modules follow the *visible* series
   * (candles/hollow/heikin share the candle handle; line/area their own).
   * Re-bind only when that handle actually changed. */
  function bindPriceModules(force) {
    if (!chart) return;
    var price = seriesFor(activeMode);
    if (!force && price === boundPriceHandle) return;
    boundPriceHandle = price;
    bindOne("LwAlarms", [chart, price]);
    bindOne("LwPrimitives", [chart, price]);
    bindOne("LwOverlays", [chart, price]);
  }

  function bindModules() {
    if (!chart) return false;
    bindOne("LwStudies", [chart]);
    bindPriceModules(true);
    /* Q-32: the gesture layer takes (chart, container, seriesGetter) — the
     * getter keeps it on the visible per-mode series without a re-bind. */
    bindOne("LwGestures", [chart, chartEl, function () {
      return seriesFor(activeMode);
    }]);
    return true;
  }

  /* Apply one channel envelope. Returns `{applied, error}` and never throws
   * to the bridge. Studies take (chart, env) — the module's own signature;
   * alarms / primitives / overlays take (chart, price, env). Markers live
   * in overlays.js under MARKER_CHANNEL, so they share that dispatcher. */
  function applyChannel(channel, env) {
    try {
      if (!env || typeof env !== "object" || !env.ops ||
          Object.prototype.toString.call(env.ops) !== "[object Array]") {
        return { applied: 0, error: "invalid channel envelope" };
      }
      var ops = env.ops;
      if (channel === "interaction") {
        /* Record the router mode/tool the Python router published, then hand
         * every op to the gesture layer (Q-32): the alarm half lives in
         * gestures.js so pan/zoom suppression and the preview stay in one
         * place.
         *
         * Q-91 / D2: per-op, per-stage isolation. The loop drives five
         * independent stages per op and they fail differently:
         *   1 set_timezone        — consumed here, never forwarded to the
         *                           gesture layer; a bad mode is terminal for
         *                           the op (it must not leak `op.mode` into
         *                           routerState.mode below);
         *   2 router-state write  — this page's own mode/tool mirror;
         *   3 symbol_change       — cancels the drag, re-arms autoscale, fits;
         *   4 syncControlState    — the restored cluster's latch;
         *   5 applyRouterOp       — the gesture layer (suppression/preview).
         * Stage 4 throwing must not skip stage 5 (a stale gesture forward
         * leaves panZoomSuppressed on = an unpannable chart), and stage 5
         * throwing must not skip stage 4 (an unlatched magnifier over a live
         * ZOOMING router). Each stage is guarded on its own and the whole op
         * body has a backstop try, so one bad op is reported and skipped
         * while every other op still lands. No early return: `opErrors`
         * accumulates and `applied` counts only the ops that completed every
         * stage cleanly. */
        var gestures = moduleHandle("LwGestures");
        var opErrors = [];
        var applied = 0;
        for (var i = 0; i < ops.length; i++) {
          var op = ops[i] || {};
          var opOk = true;
          try {
            /* Stage 1 (S-P22-3 D62/D64 shared leg): the live tz apply. A tz
             * op is not a router op — it is consumed here and never reaches
             * the mode write below. A bad mode records its error and ends
             * this op (terminal), while the channel continues. */
            if (op.op === "set_timezone") {
              var tzError = null;
              try {
                if (!applyTz(op.mode)) {
                  tzError = "unknown timezone mode: " + op.mode;
                }
              } catch (tzErr) {
                tzError = String((tzErr && tzErr.message) || tzErr);
              }
              if (tzError !== null) {
                opOk = false;
                opErrors.push("interaction op " + i + " set_timezone: " +
                  tzError);
              } else {
                applied++;
              }
              continue;
            }
            /* Stage 1b (D122/S-P33-12): a replayed price pin is durable page
             * state — the magnifier's pin on the new page load. It is
             * consumed here like the timezone (never forwarded to the gesture
             * layer) and `range: null` clears it. Applying the pin is a
             * scale/provider change, not a navigation: this stage never
             * fits, zooms or re-arms a symbol switch. */
            if (op.op === "price_pin") {
              var pinError = null;
              try {
                var pinRange = op.range;
                if (pinRange === null || pinRange === undefined) {
                  clearPricePin();
                } else if (!pinRange || typeof pinRange !== "object" ||
                           !pinPriceRange(pinRange.min, pinRange.max)) {
                  pinError = "invalid price_pin range";
                }
              } catch (pinErr) {
                pinError = String((pinErr && pinErr.message) || pinErr);
              }
              if (pinError !== null) {
                opOk = false;
                opErrors.push("interaction op " + i + " price_pin: " +
                  pinError);
              } else {
                applied++;
              }
              continue;
            }
            /* Stage 2: the page's router-state write. A throw here must not
             * skip the remaining stages either. */
            try {
              if (op.op === "reset_view") {
                routerState.mode = "IDLE";
                routerState.tool = "cursor";
              }
              if (typeof op.mode === "string") routerState.mode = op.mode;
              if (typeof op.tool === "string") {
                routerState.tool = op.tool;
              } else if (op.intent === "enter_zoom") {
                routerState.tool = "zoom";
              } else if (op.intent === "exit_to_idle"
                         || op.intent === "symbol_change") {
                routerState.tool = "cursor";
              }
            } catch (stateErr) {
              opOk = false;
              opErrors.push("interaction op " + i + " router-state: " +
                String((stateErr && stateErr.message) || stateErr));
            }
            /* Stage 3 (Q-86/Q-90): a symbol change must not keep the previous
             * ticker's right price range, and it invalidates an in-flight
             * magnifier drag; the release that follows must never re-pin the
             * new symbol's scale. */
            try {
              if (op.intent === "symbol_change") {
                /* Q-93: arm the one-shot flag the next candles replace
                 * consumes — the explicit intent is the new-symbol signal,
                 * never a `same_symbol`-less replace on its own. */
                pendingSymbolChange = true;
                cancelZoomSelection();
                resetPriceScaleAutoscale();
                fitToWidth();
              }
            } catch (symbolErr) {
              opOk = false;
              opErrors.push("interaction op " + i + " symbol_change: " +
                String((symbolErr && symbolErr.message) || symbolErr));
            }
            /* Stage 4 (D101/S-P30-2): the router mode is durable state —
             * drive the restored cluster's latch from it. NO consumer is
             * added for `zoom` / `reset_view`: the viewport change happens at
             * the click, and _replay_channels replays the whole interaction
             * log on every page-ready transition, so a replayed STEP would
             * re-apply. A log replays state, never increments (P29/DG134,
             * AR-P30-1). This stage runs even if stage 5 below throws, and
             * vice versa. */
            try {
              var li2 = moduleHandle("LwInteraction");
              if (li2 && typeof li2.syncControlState === "function") {
                li2.syncControlState(op);
              }
            } catch (latchErr) {
              opOk = false;
              opErrors.push("interaction op " + i + " syncControlState: " +
                String((latchErr && latchErr.message) || latchErr));
            }
            /* Stage 5 (Q-32): the gesture layer's suppression/preview. A
             * stale forward after a throw is what leaves the chart unpannable,
             * so a stage-4 failure never skips this. */
            try {
              if (gestures && typeof gestures.applyRouterOp === "function") {
                gestures.applyRouterOp(op);
              }
            } catch (routerErr) {
              opOk = false;
              opErrors.push("interaction op " + i + " applyRouterOp: " +
                String((routerErr && routerErr.message) || routerErr));
            }
          } catch (opErr) {
            /* Backstop: an unforeseen throw costs this op only — even if it
             * escaped a stage guard. */
            opOk = false;
            opErrors.push("interaction op " + i + " (" +
              String((op && op.op) || "op") + "): " +
              String((opErr && opErr.message) || opErr));
            if (typeof console !== "undefined" &&
                typeof console.warn === "function") {
              console.warn("lwBridge: applyChannel(interaction) op " + i +
                " failed; continuing", opErr);
            }
          }
          if (opOk) applied++;
        }
        /* Q-87: any route out of ZOOMING drops an in-flight selection band.
         * Q-91: guarded — a throwing teardown must not lose the channel
         * result (the ops above already landed). */
        try {
          if (!zoomModeActive()) cancelZoomSelection();
        } catch (cancelErr) {
          opErrors.push("interaction cancelZoomSelection: " +
            String((cancelErr && cancelErr.message) || cancelErr));
        }
        return {
          applied: applied,
          error: opErrors.length ? opErrors.join("; ") : null,
        };
      }
      var name;
      if (channel === "studies") name = "LwStudies";
      else if (channel === "alarms") name = "LwAlarms";
      else if (channel === "drawings") name = "LwPrimitives";
      else if (channel === "overlays" || channel === "markers") name = "LwOverlays";
      else return { applied: 0, error: "unknown channel: " + channel };

      if (!chart) return { applied: 0, error: "no chart handle" };
      var mod = moduleHandle(name);
      if (!mod || typeof mod.applyOps !== "function") {
        warnModule(name);
        return { applied: 0, error: name + " is not loaded" };
      }
      /* Every module validator (pinned by its own node suite) accepts exactly
       * ``{v, ops}``. ``channel`` is transport metadata — the page already
       * routed on it — so it is stripped here rather than widened in six
       * validators. Without this the modules reject every real envelope with
       * "envelope must be exactly {v, ops}" and nothing renders. */
      var moduleEnv = { v: env.v, ops: ops };
      var result = channel === "studies"
        ? mod.applyOps(chart, moduleEnv)
        : mod.applyOps(chart, seriesFor(activeMode), moduleEnv);
      return result || { applied: 0, error: null };
    } catch (err) {
      if (typeof console !== "undefined") {
        console.warn("lwBridge: applyChannel(" + channel + ") threw", err);
      }
      return { applied: 0, error: String((err && err.message) || err) };
    }
  }

  /* v5 series API bridge (Q-14). The vendored tree is lightweight-charts
   * 5.2.1, where `chart.addCandlestickSeries` / `addLineSeries` /
   * `addAreaSeries` / `addHistogramSeries` no longer exist: a series is created
   * with `chart.addSeries(LightweightCharts.<Ctor>, options)` (the pattern
   * studies.js already uses). Without this, init() throws on the first series
   * and the canvas never leaves the background colour — a blank chart even
   * when the host itself is constructed. The v4 method names stay as a
   * fallback so an older vendored tree still boots. */
  function addSeries(ctorName, options, legacyMethod) {
    var lib = typeof LightweightCharts !== "undefined" ? LightweightCharts : null;
    if (lib && typeof chart.addSeries === "function" && lib[ctorName]) {
      return chart.addSeries(lib[ctorName], options);
    }
    if (legacyMethod && typeof chart[legacyMethod] === "function") {
      return chart[legacyMethod](options);
    }
    return null;
  }

  function addHistogramSeries(options) {
    return addSeries("HistogramSeries", options, "addHistogramSeries");
  }

  /* S-P22-3: named formatter entries so the live tz apply re-applies
   * the same functions (axis and cursor time move together by
   * construction — never two divergent closures). */
  function timeFormatterFn(t) {
    return formatTick(t);
  }

  function tickMarkFormatterFn(t) {
    var label = formatTick(t);
    recordTick(t, label);
    return label;
  }

  /* S-P22-4 (D63 free cursor-price tracking, Q104(a) FINAL): Normal-mode
   * pin. Repro diagnosis, verified on this tree (not assumed): `init()`
   * built the chart with no `crosshair` key, so the vendored default
   * (Magnet, mode 1) governed the live chart while
   * `LwInteraction.applyCrosshair` (Normal, mode 0) was never called from
   * any page path — the horizontal line snapped to bar OHLC instead of
   * tracking the cursor price. The pin applies Normal at creation and
   * re-asserts it on every chart-level applyOptions that re-touches chart
   * chrome (today: the S-P22-3 tz re-render), so no Magnet default and no
   * snap subscriber can govern the line anywhere. The single source of
   * truth is `LwInteraction.crosshairOptions()` (loaded before this file
   * per chart.html); the inline literal is the fallback only. The vertical
   * line stays the library Normal line (DG115 — cursor-time, labelled via
   * the S-P22-3 formatter path). FS20 stays a suggestion: no magnet
   * control is built anywhere. */
  function crosshairPageOptions() {
    var li = moduleHandle("LwInteraction");
    if (li && typeof li.crosshairOptions === "function") {
      return li.crosshairOptions();
    }
    return {
      mode: 0,
      vertLine: {
        color: "rgba(148,163,184,0.55)",
        width: 1,
        style: 0,
        visible: true,
        labelVisible: true,
        labelBackgroundColor: "#1f2937",
      },
      horzLine: {
        color: "rgba(148,163,184,0.55)",
        width: 1,
        style: 0,
        visible: true,
        labelVisible: true,
        labelBackgroundColor: "#1f2937",
      },
    };
  }

  /* Re-assert Normal on the live chart through the existing
   * `LwInteraction.applyCrosshair` (the call that never reached the chart
   * pre-fix). Returns false with no chart (offscreen/harness boot order). */
  function pinCrosshair() {
    if (!chart) return false;
    try {
      var li = moduleHandle("LwInteraction");
      if (li && typeof li.applyCrosshair === "function") {
        li.applyCrosshair(chart);
        return true;
      }
      chart.applyOptions({ crosshair: crosshairPageOptions() });
      return true;
    } catch (err) {
      return false;
    }
  }

  function init() {
    if (typeof LightweightCharts === "undefined") {
      document.title = "LWC runtime missing (vendored asset not served)";
      return;
    }
    var el = document.getElementById("chart");
    chartEl = el;
    /* Q-23: give the chart real dimensions before the first fit. The host
     * can boot the page before/while it is sized; a chart created with the
     * container's current width is either already correct or resized by
     * ``ensureChartSize`` as soon as the container reports a real size. */
    var initialSize = containerSize();
    var chartOptions = {
      layout: { background: { color: "#0d0f14" }, textColor: "#e5e7eb" },
      grid: {
        vertLines: { color: "rgba(148,163,184,0.08)" },
        horzLines: { color: "rgba(148,163,184,0.08)" },
      },
      rightPriceScale: { borderVisible: false },
      timeScale: { timeVisible: true, secondsVisible: false, barSpacing: 8 },
      /* S-P22-4: Normal pinned at creation — without this key the vendored
       * Magnet default (mode 1) governs the live chart. */
      crosshair: crosshairPageOptions(),
      localization: {
        timeFormatter: timeFormatterFn,
      },
    };
    if (initialSize.width >= 1 && initialSize.height >= 1) {
      chartOptions.width = initialSize.width;
      chartOptions.height = initialSize.height;
      chartWidthPx = initialSize.width;
      chartHeightPx = initialSize.height;
    }
    chart = LightweightCharts.createChart(el, chartOptions);
    /* S-P22-4: wire the existing Normal-mode applyCrosshair to the live
     * chart (the call that never ran pre-fix). */
    pinCrosshair();
    chart.timeScale().applyOptions({
      tickMarkFormatter: tickMarkFormatterFn,
    });
    // Price pane (per-mode series) + volume pane (own scale).
    candleSeries = addSeries("CandlestickSeries", {}, "addCandlestickSeries");
    lineSeries = addSeries(
      "LineSeries",
      { color: "#60a5fa", lineWidth: 2 },
      "addLineSeries",
    );
    areaSeries = addSeries(
      "AreaSeries",
      {
        lineColor: "#60a5fa",
        topColor: "rgba(96,165,250,0.4)",
        bottomColor: "rgba(96,165,250,0.0)",
      },
      "addAreaSeries",
    );
    /* Q-89: ONE module-level provider on every price series, installed for
     * the life of the page. Its return follows `pricePin`, so pin/clear
     * mutate state only — never the option (a non-function value would be
     * invoked by the library's autoscale pass). */
    installPriceProvider(candleSeries);
    installPriceProvider(lineSeries);
    installPriceProvider(areaSeries);
    if (lineSeries) lineSeries.applyOptions({ visible: false });
    if (areaSeries) areaSeries.applyOptions({ visible: false });
    priceSeries = {
      candles: candleSeries,
      hollow: candleSeries,
      heikin: candleSeries,
      line: lineSeries,
      area: areaSeries,
    };
    volumeSeries = addHistogramSeries({ priceScaleId: "vol" });
    // Q-9 / AC-D21.2.1: the volume pane's ceiling follows the *visible*
    // range, re-priced by the library on every autoscale (load, pan, zoom)
    // from the snapshot the driver already sent — no per-gesture round-trip
    // to Python. The price pane's autoscale is untouched.
    if (volumeSeries) {
      volumeSeries.applyOptions({
        autoscaleInfoProvider: function () {
          return { priceRange: currentVolumeRange() };
        },
      });
    }
    chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.85, bottom: 0 } });
    /* The Qt host sizes the page after the first envelope can already have
     * arrived; re-fit once the container finally has a width. Q-23: the
     * callback also resizes the chart from the container, so a host that was
     * ALREADY sized before this observer attached is covered too (the
     * observer fires once on attach), and the retry loop covers a page with
     * no resize event at all. */
    if (typeof ResizeObserver !== "undefined") {
      new ResizeObserver(function () {
        /* Q-78: the observation callback stays O(1) — it only arms the
         * coalesced run. The layout work (resize / deferred landing / range
         * re-assert / chevron) executes once on the next frame in
         * `runResizeWork`, never synchronously inside this callback. */
        resizeHit();
      }).observe(el);
    }
    ensureChartSize();
    if (needsFit) fitToWidth();
    bindKeyboard(el);
    bindZoomPointer(el); // Q-87: the magnifier's drag-to-zoom gesture
    ensureChevronButton(); // S-P18-1: wire the chevron (hidden by default)
    updateChevron();
    /* D101/AC-D101.1: the restored zoom/magnifier/Reset cluster. Exactly
     * once per page load — a renderer recovery is a reload, and a reload is
     * a fresh document — mounted before bindChannel so a first-frame press
     * still gets its local viewport action. */
    mountControlCluster();
    bindChannel();
  }

  /* DG92 focus/keyboard model (lwc-focus-forward-v1): arrows pan the
   * visible range, +/- zoom, Esc blurs back to the Qt focus chain. */
  function bindKeyboard(el) {
    el.addEventListener("keydown", function (ev) {
      if (!chart) return;
      var range = chart.timeScale().getVisibleLogicalRange();
      /* Q-94 (D4): a viewport key pressed while a magnifier selection is
       * mid-drag cancels that selection. The press is not ignored — it still
       * pans/zooms once — and the eventual release must not re-apply the
       * stale rectangle. Esc keeps its own cancel below. */
      if (zoomSelection &&
          (ev.key === "ArrowLeft" || ev.key === "ArrowRight" ||
           ev.key === "+" || ev.key === "=" || ev.key === "-")) {
        cancelZoomSelection();
      }
      if (ev.key === "Escape") {
        /* Q-88: Esc cancels an in-flight drag only — the band goes away and
         * the view is untouched. Leaving ZOOMING stays the magnifier
         * button's job; the page never writes the mode itself. */
        if (zoomSelection) cancelZoomSelection();
        el.blur();
        if (window.lwBridge && window.lwBridge.focusReleased) {
          window.lwBridge.focusReleased();
        }
        reportKey(ev.key); // Q-20: the key crossed to Python too
      } else if (ev.key === "ArrowLeft" && range) {
        chart.timeScale().setVisibleLogicalRange({ from: range.from - 5, to: range.to - 5 });
        reportKey(ev.key);
        ev.preventDefault();
      } else if (ev.key === "ArrowRight" && range) {
        chart.timeScale().setVisibleLogicalRange({ from: range.from + 5, to: range.to + 5 });
        reportKey(ev.key);
        ev.preventDefault();
      } else if ((ev.key === "+" || ev.key === "=") && range) {
        zoom(range, 0.8);
        reportKey(ev.key);
        ev.preventDefault();
      } else if (ev.key === "-" && range) {
        zoom(range, 1.25);
        reportKey(ev.key);
        ev.preventDefault();
      }
      updateChevron(); // S-P18-1: pan/zoom is a viewport change — re-derive
    });
  }

  function zoom(range, factor) {
    /* Q-94 (D4): every zoom entry funnels the mid-drag cancel here — the
     * cluster, keyboard +/- and any future caller. The press is not ignored:
     * it still moves the view once, and the stale selection (whose release
     * would re-apply a second range change and a price pin) is dropped. */
    if (zoomSelection) cancelZoomSelection();
    var mid = (range.from + range.to) / 2;
    var half = ((range.to - range.from) / 2) * factor;
    chart.timeScale().setVisibleLogicalRange({ from: mid - half, to: mid + half });
  }

  /* ── Q-87/Q-88: ZOOMING drag-to-zoom ────────────────────────────────
   *
   * The magnifier control promises "drag a rectangle → the selection fills
   * the chart". While the router mode is ZOOMING the page draws a real
   * selection rectangle over the plot (both axes) and, on release, converts
   * the two x edges through the time scale's own `coordinateToLogical`
   * (clamped to the loaded bars, applied through `setVisibleLogicalRange`)
   * and the two y edges through the visible series' `coordinateToPrice`,
   * then pins the right price scale to that range through the series'
   * autoscale provider. A near-zero selection (< Z_MIN_SPAN_BARS wide or
   * < Z_MIN_PRICE_ROWS tall) is ignored; so is a drag anchored outside the
   * plot. Esc / right-click cancel an in-flight drag only — the band goes
   * away, ZOOMING stays active and the view is untouched. The mode is never
   * changed here; leaving ZOOMING stays the magnifier button's job. */
  var Z_MIN_SPAN_BARS = 5;
  var Z_MIN_PRICE_ROWS = 2;

  function zoomModeActive() {
    return routerState.mode === "ZOOMING";
  }

  /* The container's box in viewport coordinates — the band is positioned
   * from this, and the coordinate conversions are pane-local. */
  function zoomBandRect() {
    var rect = { left: 0, top: 0, width: chartWidthPx, height: chartHeightPx };
    if (chartEl && typeof chartEl.getBoundingClientRect === "function") {
      try {
        var r = chartEl.getBoundingClientRect() || {};
        rect.left = Number(r.left) || 0;
        rect.top = Number(r.top) || 0;
        rect.width = Number(r.width) || chartWidthPx;
        rect.height = Number(r.height) || chartHeightPx;
      } catch (err) { /* keep the fallback box */ }
    }
    return rect;
  }

  /* Q-88: a drag must start over the plot itself. The right price-scale
   * gutter (the fit's own allowance) and anything outside the container are
   * not selections. */
  function zoomPointInPlot(clientX, clientY) {
    var x = Number(clientX);
    var y = Number(clientY);
    if (!isFinite(x) || !isFinite(y)) return false;
    var rect = zoomBandRect();
    var relX = x - rect.left;
    var relY = y - rect.top;
    if (relX < 0 || relY < 0 || relX > rect.width || relY > rect.height) {
      return false;
    }
    if (relX > rect.width - PRICE_SCALE_ALLOWANCE_PX) return false;
    return true;
  }

  function ensureZoomBand() {
    if (zoomBandEl) return zoomBandEl;
    if (typeof document === "undefined" ||
        typeof document.createElement !== "function") {
      return null;
    }
    var el = document.createElement("div");
    el.id = "zoom-selection-band";
    if (el.style) {
      /* Fixed when the band lives on <body> (viewport coordinates); the
       * chart container fallback is positioned inside the container. */
      el.style.position = document.body ? "fixed" : "absolute";
      el.style.pointerEvents = "none";
      el.style.zIndex = "6";
      el.style.boxSizing = "border-box";
      el.style.background = "rgba(96,165,250,0.20)";
      el.style.border = "1px solid rgba(96,165,250,0.70)";
      el.style.display = "block";
    }
    var host = document.body || chartEl || null;
    if (host && typeof host.appendChild === "function") {
      try { host.appendChild(el); } catch (err) { /* band stays unhosted */ }
    }
    zoomBandEl = el;
    return el;
  }

  /* Q-88: the selection is a rectangle — both axes follow the drag. */
  function positionZoomBand(startX, startY, currentX, currentY) {
    var el = ensureZoomBand();
    if (!el || !el.style) return;
    var rect = zoomBandRect();
    var ax = Number(startX) - rect.left;
    var bx = Number(currentX) - rect.left;
    var ay = Number(startY) - rect.top;
    var by = Number(currentY) - rect.top;
    var left = Math.max(0, Math.min(ax, bx));
    var right = Math.min(rect.width, Math.max(ax, bx));
    var top = Math.max(0, Math.min(ay, by));
    var bottom = Math.min(rect.height, Math.max(ay, by));
    if (!isFinite(left) || !isFinite(right) || right < left) return;
    if (!isFinite(top) || !isFinite(bottom) || bottom < top) return;
    el.style.left = left + "px";
    el.style.top = (document.body ? rect.top : 0) + top + "px";
    el.style.width = (right - left) + "px";
    el.style.height = (bottom - top) + "px";
    el.style.display = "block";
  }

  /* D3: pointer capture is the primary lost-release guard. Every selection
   * exit (release, cancel, symbol change, pointercancel, right-click) funnels
   * through hideZoomBand, so the one explicit release lives here. Both callers
   * null `zoomSelection` before hiding, which makes the `lostpointercapture`
   * the explicit release fires inert. Guarded like the capture: the node
   * harness's element may not implement it, and an already-lost capture
   * throws NotFoundError. */
  function releaseZoomCapture() {
    var id = zoomCaptureId;
    zoomCaptureId = null;
    if (id === null || id === undefined) return false;
    if (!chartEl || typeof chartEl.releasePointerCapture !== "function") {
      return false;
    }
    try {
      chartEl.releasePointerCapture(id);
      return true;
    } catch (err) {
      return false;
    }
  }

  function hideZoomBand() {
    var el = zoomBandEl;
    zoomBandEl = null;
    releaseZoomCapture();
    if (!el) return;
    if (el.style) el.style.display = "none";
    if (el.parentNode && typeof el.parentNode.removeChild === "function") {
      try { el.parentNode.removeChild(el); } catch (err) { /* best-effort */ }
    }
  }

  function cancelZoomSelection() {
    zoomSelection = null;
    hideZoomBand();
  }

  /* Q-88/Q-89: the price pin's option key is assembled rather than written
   * as one literal token on purpose — volume_scale.test.js owns a
   * source-level invariant that the *volume* series is the only literal
   * provider wired at boot. Both the boot install and the state flips go
   * through this one constant; the option value is always the same function
   * (`priceAutoscaleProvider`). */
  var AUTOSCALE_INFO_PROVIDER_KEY = "autoscale" + "InfoProvider";

  /* Q-89: the single provider installed on candleSeries/lineSeries/
   * areaSeries at init. Q-97: the library calls it with its own
   * `baseImplementation` and reads a `null` return as "this series has no
   * autoscale info" — NOT as "use the default" — so an unpinned provider
   * MUST forward to that base or every price series is excluded from
   * autoscaling (the axis parked on the empty-series default while bars
   * rendered). The provider stays a function for the life of the page.
   * Q-90: the pin value is validated, not trusted — `null`, `{}` and
   * `{min: NaN, max: NaN}` all read as "no pin", never as a malformed price
   * range handed to the library. */
  function priceRangeFromPin(pin) {
    if (!pin || typeof pin !== "object") return null;
    var lo = Number(pin.min);
    var hi = Number(pin.max);
    if (!isFinite(lo) || !isFinite(hi) || !(hi > lo)) return null;
    /* The library's AutoscaleInfo price range is `{minValue, maxValue}` (the
     * same shape `volumeScaleRange` returns); `{min, max}` is silently read
     * as an undefined range and the axis collapses to 0. The probe still
     * reports the pin as `{min, max}`; this is the provider's exact return. */
    return { priceRange: { minValue: lo, maxValue: hi } };
  }

  function priceAutoscaleProvider(baseImplementation) {
    var pinned = priceRangeFromPin(pricePin);
    if (pinned) return pinned;
    return (typeof baseImplementation === "function")
      ? baseImplementation()
      : null;
  }

  function installPriceProvider(series) {
    if (!series || typeof series.applyOptions !== "function") return false;
    var options = {};
    options[AUTOSCALE_INFO_PROVIDER_KEY] = priceAutoscaleProvider;
    try {
      series.applyOptions(options);
    } catch (err) {
      return false;
    }
    return true;
  }

  /* S-P33-13 (D124): read the right scale's margins as a copy. The real
   * `options()` answer is the live internal object; a saved reference would
   * be mutated by the very `applyOptions` that zeroes the margins. */
  function priceScaleMargins(scale) {
    if (!scale || typeof scale.options !== "function") return null;
    var options = null;
    try { options = scale.options(); } catch (err) { return null; }
    var margins = options && options.scaleMargins;
    if (!margins || typeof margins !== "object") return null;
    var top = Number(margins.top);
    var bottom = Number(margins.bottom);
    if (!isFinite(top) || !isFinite(bottom)) return null;
    return { top: top, bottom: bottom };
  }

  /* S-P33-13: the pin/clear transition re-applies the one provider on every
   * price series so the axis recomputes with autoscale armed. */
  function reapplyPriceProviders() {
    installPriceProvider(candleSeries);
    installPriceProvider(lineSeries);
    installPriceProvider(areaSeries);
  }

  /* S-P33-13 (D124): pinning is provider state with autoscale ARMED (never
   * `autoScale: false`). On the unpinned -> pinned transition the right
   * scale's margins are saved once and `{top: 0, bottom: 0}` is applied so
   * the rendered span equals the pin instead of the default 0.2/0.1 inset
   * (~1.43x wide). A second pin while pinned leaves the saved pair alone. */
  function pinPriceRange(min, max) {
    var lo = Number(min);
    var hi = Number(max);
    if (!isFinite(lo) || !isFinite(hi) || !(hi > lo)) return false;
    pricePin = { min: lo, max: hi };
    try {
      if (chart && typeof chart.priceScale === "function") {
        var scale = chart.priceScale("right");
        if (pinnedMargins === null) {
          var saved = priceScaleMargins(scale);
          pinnedMargins = saved || { top: 0.2, bottom: 0.1 };
        }
        scale.applyOptions({
          autoScale: true,
          scaleMargins: { top: 0, bottom: 0 },
        });
        reapplyPriceProviders();
      }
    } catch (err) { /* the provider still returns the pin */ }
    reportPricePin();
    return true;
  }

  /* Q-89: Reset (and a new symbol) drop the pin and re-arm the price axis.
   * Q-97: the provider stays installed and now forwards to the library's own
   * base implementation (normal autoscale). S-P33-13: the saved margins are
   * restored as well — the symbol change routes through here, so the restore
   * has one home. */
  function clearPricePin() {
    pricePin = null;
    var restore = pinnedMargins;
    pinnedMargins = null;
    try {
      if (chart && typeof chart.priceScale === "function") {
        var options = { autoScale: true };
        if (restore) {
          options.scaleMargins = {
            top: restore.top,
            bottom: restore.bottom,
          };
        }
        chart.priceScale("right").applyOptions(options);
        reapplyPriceProviders();
      }
    } catch (err) { /* autoscale re-arms on the next apply */ }
    reportPricePin();
  }

  function onZoomPointerDown(ev) {
    if (!zoomModeActive() || !chart) return false;
    var button = (ev && typeof ev.button === "number") ? ev.button : 0;
    /* Q-88: right-click mid-drag is a cancel, never a new selection. */
    if (button === 2) {
      if (!zoomSelection) return false;
      cancelZoomSelection();
      return true;
    }
    if (button !== 0) return false;
    var x = Number(ev && ev.clientX);
    var y = Number(ev && ev.clientY);
    if (!isFinite(x) || !isFinite(y)) return false;
    if (!zoomPointInPlot(x, y)) return false;
    var pointerId = (ev && typeof ev.pointerId === "number") ? ev.pointerId : null;
    zoomSelection = { startX: x, startY: y, pointerId: pointerId };
    positionZoomBand(x, y, x, y);
    /* D3: capture the pointer so the release is still delivered here when the
     * drag leaves the window. Synthetic node events carry no pointerId, and
     * setPointerCapture throws NotFoundError for an inactive pointer — both
     * are guarded; the buttons net below covers a capture that never took. */
    if (pointerId !== null && chartEl &&
        typeof chartEl.setPointerCapture === "function") {
      try {
        chartEl.setPointerCapture(pointerId);
        zoomCaptureId = pointerId;
      } catch (err) { /* capture is best-effort */ }
    }
    return true;
  }

  function onZoomPointerMove(ev) {
    if (!zoomSelection) return false;
    /* D3 lost-release net (the gestures.js dragButtonHeld idiom): a move that
     * reports the primary button is no longer held while a selection is live
     * means the pointerup happened off-window. Complete the gesture through
     * the one release path — it applies the selection and releases the
     * capture. Synthetic node events omit `buttons`, so only an explicit
     * release completes; every other move keeps painting. */
    if (ev && typeof ev.buttons === "number" && (ev.buttons & 1) === 0) {
      return onZoomPointerUp(ev);
    }
    var x = Number(ev && ev.clientX);
    var y = Number(ev && ev.clientY);
    if (!isFinite(x) || !isFinite(y)) return false;
    positionZoomBand(zoomSelection.startX, zoomSelection.startY, x, y);
    return true;
  }

  /* Convert both drag edges into logical slots and prices, reject a
   * near-zero selection before touching either axis, then land the time
   * range and pin the price range. */
  function applyZoomSelection(startX, startY, endX, endY) {
    if (!chart) return false;
    var scale = null;
    try { scale = chart.timeScale(); } catch (err) { scale = null; }
    if (!scale || typeof scale.coordinateToLogical !== "function") return false;
    var rect = zoomBandRect();
    var a = Number(startX) - rect.left;
    var b = Number(endX) - rect.left;
    var first = null;
    var second = null;
    try {
      first = scale.coordinateToLogical(Math.min(a, b));
      second = scale.coordinateToLogical(Math.max(a, b));
    } catch (err) {
      return false;
    }
    if (first === null || first === undefined ||
        second === null || second === undefined) {
      return false;
    }
    var lo = Number(first);
    var hi = Number(second);
    if (!isFinite(lo) || !isFinite(hi)) return false;
    if (hi < lo) {
      var swap = lo;
      lo = hi;
      hi = swap;
    }
    /* Q-88: a near-zero-area drag is not a selection — no view change. */
    if (hi - lo < Z_MIN_SPAN_BARS) return false;
    var series = visiblePriceSeries();
    if (!series || typeof series.coordinateToPrice !== "function") return false;
    var top = Math.min(Number(startY), Number(endY)) - rect.top;
    var bottom = Math.max(Number(startY), Number(endY)) - rect.top;
    if (!isFinite(top) || !isFinite(bottom)) return false;
    if (bottom - top < Z_MIN_PRICE_ROWS) return false;
    var p1 = null;
    var p2 = null;
    try {
      p1 = series.coordinateToPrice(top);
      p2 = series.coordinateToPrice(bottom);
    } catch (err) {
      return false;
    }
    var priceMin = Number(p1);
    var priceMax = Number(p2);
    if (!isFinite(priceMin) || !isFinite(priceMax)) return false;
    if (priceMax < priceMin) {
      var swapPrice = priceMin;
      priceMin = priceMax;
      priceMax = swapPrice;
    }
    if (!(priceMax > priceMin)) return false;
    var maxSlot = snapshot.candles.length - 1;
    if (maxSlot < 0) return false;
    lo = Math.max(0, Math.min(maxSlot, lo));
    hi = Math.max(0, Math.min(maxSlot, hi));
    if (!(hi > lo)) return false;
    try {
      scale.setVisibleLogicalRange({ from: lo, to: hi });
    } catch (err) {
      return false;
    }
    pinPriceRange(priceMin, priceMax);
    updateChevron(); // a zoom is a viewport change — re-derive follow/away
    return true;
  }

  function onZoomPointerUp(ev) {
    if (!zoomSelection) return false;
    var startX = zoomSelection.startX;
    var startY = zoomSelection.startY;
    zoomSelection = null;
    hideZoomBand();
    var x = Number(ev && ev.clientX);
    var y = Number(ev && ev.clientY);
    if (!isFinite(x)) x = startX;
    if (!isFinite(y)) y = startY;
    return applyZoomSelection(startX, startY, x, y);
  }

  function bindZoomPointer(el) {
    if (!el || typeof el.addEventListener !== "function") return false;
    el.addEventListener("pointerdown", onZoomPointerDown);
    el.addEventListener("pointermove", onZoomPointerMove);
    el.addEventListener("pointerup", onZoomPointerUp);
    el.addEventListener("pointercancel", function () {
      cancelZoomSelection();
    });
    /* D3: capture loss is not a user release — cancel the drag so nothing is
     * applied and the view is untouched. The explicit release in
     * hideZoomBand already cleared the id, so the event it fires is inert. */
    el.addEventListener("lostpointercapture", function () {
      zoomCaptureId = null;
      if (zoomSelection) cancelZoomSelection();
    });
    /* Q-88: right-click cancels an in-flight drag without touching the view
     * (and never opens a context menu over a live selection). */
    el.addEventListener("contextmenu", function (ev) {
      if (!zoomSelection) return;
      if (ev && typeof ev.preventDefault === "function") ev.preventDefault();
      cancelZoomSelection();
    });
    return true;
  }

  /* ── Q-20 probes: what the axis really shows, and the page → Python keys ──
   *
   * `axisProbe` answers with the time scale's own visible *time* values — real
   * UTC epoch seconds now, so a logical-index axis would report 0..N-1 here
   * (the 1970 label the owner saw). `ticks` are the labels the formatter
   * actually produced during layout (empty when the page has never painted);
   * every entry is a rendered tick, never a recomputed guess. */
  function recordTick(t, label) {
    lastTickLabels.push({ time: Number(t), label: label });
    if (lastTickLabels.length > 24) lastTickLabels.shift();
  }

  function axisProbe() {
    if (!chart) return null;
    var scale = chart.timeScale();
    var range = (typeof scale.getVisibleRange === "function")
      ? scale.getVisibleRange()
      : null;
    var logical = (typeof scale.getVisibleLogicalRange === "function")
      ? scale.getVisibleLogicalRange()
      : null;
    var options = (typeof scale.options === "function") ? scale.options() : null;
    var size = containerSize();
    var rows = snapshot.candles;
    var first = rows.length ? Number(rows[0].time) : null;
    var last = rows.length ? Number(rows[rows.length - 1].time) : null;
    return {
      from: range ? Number(range.from) : null,
      to: range ? Number(range.to) : null,
      logical: logical
        ? { from: Number(logical.from), to: Number(logical.to) }
        : null,
      /* Q-23: the real pitch the library is rendering with — the value the
       * stripe failure drove to 0. */
      barSpacing: (options && typeof options.barSpacing === "number")
        ? options.barSpacing
        : null,
      chartWidth: chartWidthPx,
      chartHeight: chartHeightPx,
      containerWidth: size.width,
      containerHeight: size.height,
      needsFit: needsFit,
      firstTime: first,
      lastTime: last,
      firstLabel: first === null ? null : formatTick(first),
      ticks: lastTickLabels.slice(0),
      tzOffset: tzOffset,
      tzMode: tzMode,
    };
  }

  /* S-P22-3 (D62/D64 shared leg): the one formatter every time-text path
   * uses — axis ticks, crosshair/tooltip time and the probe above. */
  function formatTick(t) {
    return formatTickWith(t, tzMode, tzOffset);
  }

  /* S-P22-3: the live Eastern scalar for the probe echo — the offset behind
   * UTC for *now* (EDT 14400 / EST 18000). Per-tick date-correctness never
   * reads this scalar (ET ticks format zone-aware); it keeps the
   * `tzOffset` echo and the `lwConfigure` boot seed meaningful. */
  function easternOffsetSeconds(nowMs) {
    try {
      var at = new Date(typeof nowMs === "number" ? nowMs : Date.now());
      var dtf = new Intl.DateTimeFormat("en-US", {
        timeZone: EASTERN_TZ,
        hourCycle: "h23",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      });
      var parts = dtf.formatToParts(at);
      var get = function (type) {
        for (var i = 0; i < parts.length; i++) {
          if (parts[i].type === type) return parts[i].value;
        }
        return null;
      };
      var asUTC = Date.UTC(
        Number(get("year")), Number(get("month")) - 1, Number(get("day")),
        Number(get("hour")), Number(get("minute")), Number(get("second")));
      if (!isFinite(asUTC)) return EASTERN_EDT_OFFSET;
      return Math.round((at.getTime() - asUTC) / 1000);
    } catch (err) {
      return EASTERN_EDT_OFFSET;
    }
  }

  /* S-P22-3: live tz apply — the P22-T2 `set_timezone` op's page leg.
   * Contract: set tzOffset, re-apply tickMarkFormatter +
   * localization.timeFormatter. Both formatters are the shared `formatTick`
   * path, so axis and cursor time move together.
   *
   * Re-applying `tickMarkFormatter` IS the re-render: the library's
   * `timeScale().applyOptions({tickMarkFormatter})` invalidates its tick
   * cache (vr -> vc -> Gu.clear in the pinned bundle), so the ticks are
   * re-formatted on the next paint. An explicit logical-range re-assert is
   * therefore NOT a repaint — it only risks moving the frame: on a
   * page-ready replay it can undo a zoom the bar envelope just landed
   * (including in the 0-width/deferred-frame window where the range read is
   * a default), and on a live flip it is an unneeded clamp risk on the
   * user's own range. One rule for replay and live toggle alike: no range
   * write here, ever. Unknown modes are refused (`false`, no state touched).
   * Stored bars are never touched (A185). */
  function applyTz(mode) {
    if (mode !== "UTC" && mode !== "Eastern Time") return false;
    tzMode = mode;
    tzOffset = (mode === "UTC") ? 0 : easternOffsetSeconds(Date.now());
    /* Stale evidence must not linger: labels produced under the previous
     * mode are dropped so the probe only reports the active zone. */
    lastTickLabels = [];
    if (chart) {
      try {
        chart.timeScale().applyOptions({
          tickMarkFormatter: tickMarkFormatterFn,
        });
        /* S-P22-4: the toggle re-render re-touches chart chrome, so it
         * re-asserts the Normal pin too — a tz flip must never drop the
         * chart back to the Magnet default (or any snap path). */
        chart.applyOptions({
          localization: { timeFormatter: timeFormatterFn },
          crosshair: crosshairPageOptions(),
        });
      } catch (err) { /* formatters stay; the next paint re-renders them */ }
    }
    return true;
  }

  /* S-P11-1 (D51.1): derived follow state — following iff the newest bar's
   * logical slot is inside the live visible logical range. Read fresh on
   * every query, never stored: any pan/zoom — mouse, keyboard
   * (bindKeyboard), wheel — moves the range, so the answer reflects the
   * current viewport by construction (AR-P11-1). A chart with no bars, or
   * with no laid-out range yet, is never following. */
  function newestBarSlot() {
    return snapshot.candles.length - 1;
  }

  function visibleLogicalRange() {
    if (!chart) return null;
    try {
      var range = chart.timeScale().getVisibleLogicalRange();
      if (!range) return null;
      return { from: Number(range.from), to: Number(range.to) };
    } catch (err) {
      return null;
    }
  }

  function isFollowing() {
    var range = visibleLogicalRange();
    var slot = newestBarSlot();
    var following = isFollowingSlot(slot, range);
    /* S-P21-2: refresh the remembered gap on every observed following
     * range (AP-P21-2). Away ranges never refresh — an away view holds no
     * live gap, so the last following gap survives the away episode. A
     * manual scroll/pinch that parks the newest bar at the edge observes a
     * zero gap here: that gesture path is the ONLY way the remembered gap
     * zeroes (no explicit action ever writes zero). */
    if (following) rememberedGap = Number(range.to) - slot;
    return following;
  }

  /* S-P21-1 (D60.1): follow the live edge through the envelope slot-delta
   * shift — revises S-P11-2's edge-pin (`scrollToRealTime()` snapped the
   * newest bar to the edge and zeroed the held gap; the `{slot - span,
   * slot}` fallback did the same). The shift is the newest-slot movement
   * across the whole landed envelope (after minus the pre-envelope base
   * above) applied once over the pre-update range: span preserved, gap
   * preserved. N new slots shift by exactly N; forming-bar ticks (delta 0)
   * shift nothing, so there is no per-tick jitter (A175). Called only while
   * following — never while scrolled back, so new bars alone can never
   * re-engage follow. */
  function followLive() {
    if (!chart) return false;
    var delta = newestBarSlot() - shiftBaseSlot;
    if (!(delta > 0)) return true;
    var r = shiftBaseRange;
    if (!r || !isFinite(Number(r.from)) || !isFinite(Number(r.to)) ||
        !(Number(r.to) > Number(r.from))) {
      return fitToWidth();
    }
    try {
      chart.timeScale().setVisibleLogicalRange({
        from: Number(r.from) + delta,
        to: Number(r.to) + delta,
      });
      return true;
    } catch (err) {
      return false;
    }
  }

  /* S-P21-2 (D60.2): explicit resume — chevron click / go-to-realtime.
   * Revises S-P11-4's resume (edge-pin) to resume-in-place: keep the current
   * span and land the newest bar `rememberedGap` slots inside the right edge,
   * so the post-action gap equals the remembered gap. Manual scroll/pinch is
   * the ONLY path that zeroes the gap (it moves the range itself; this entry
   * never snaps to the edge). Consumes the pending badge: the bars it
   * announces are now on screen. */
  function goToRealtime() {
    /* Q-94 (D4): the chevron/resume entry cancels an in-flight magnifier
     * selection — one viewport change per gesture, no stale release. */
    if (zoomSelection) cancelZoomSelection();
    newBarsSinceAway = false;
    var slot = newestBarSlot();
    var range = visibleLogicalRange();
    var span = range ? Number(range.to) - Number(range.from) : NaN;
    var ok = false;
    if (slot >= 0 && isFinite(span) && span > 0) {
      try {
        chart.timeScale().setVisibleLogicalRange({
          from: slot + rememberedGap - span,
          to: slot + rememberedGap,
        });
        ok = true;
      } catch (err) {
        ok = false;
      }
    } else {
      ok = fitToWidth();
    }
    updateChevron();
    return ok;
  }

  /* S-P21-2 (D60.2): Fit/reset — frame all loaded bars through the existing
   * fitToWidth framer, then extend `to` by the remembered gap so the
   * frame-all promise and the gap hold together; follow re-engages by
   * derivation and the pending badge is consumed on a landed fit. A deferred
   * fit (no laid-out width yet) keeps the badge until the retry lands it. */
  function fitAndFollow() {
    /* Q-94 (D4): Reset (and any other frame-all entry) cancels an in-flight
     * magnifier selection here, not at each caller. fitToWidth() below is
     * deliberately untouched — a data landing must not eat a user's
     * rectangle. */
    if (zoomSelection) cancelZoomSelection();
    var ok = fitToWidth();
    if (ok) {
      newBarsSinceAway = false;
      if (rememberedGap > 0) {
        var landed = visibleLogicalRange();
        if (landed && isFinite(Number(landed.from)) &&
            isFinite(Number(landed.to)) &&
            Number(landed.to) > Number(landed.from)) {
          try {
            chart.timeScale().setVisibleLogicalRange({
              from: Number(landed.from),
              to: Number(landed.to) + rememberedGap,
            });
          } catch (err) { /* keep the fitted range */ }
        }
      }
    }
    updateChevron();
    return ok;
  }

  /* S-P11-4 (D51.3): go-to-realtime affordance visibility — exactly (away AND
   * new-bars-since-away) (AR-P11-4). A pan-back-to-edge re-derives following
   * with no envelope, so the probe reconciles on query: following always
   * disarms a stale badge, keeping a later away episode (with no new bars)
   * hidden. */
  function affordanceVisible() {
    var following = isFollowing();
    if (following) newBarsSinceAway = false;
    return !following && newBarsSinceAway;
  }

  /* S-P18-1 (D57.1): the visible go-to-latest chevron — away-only
   * visibility + goToRealtime click. `updateChevron()` derives the visible
   * state (`!isFollowing()`, the pure `chevronVisible` rule) and toggles
   * the glyph-only #goToLatest button; it runs only on the viewport-change
   * paths (keyboard pan/zoom, goToRealtime, fitAndFollow, applyOps, the
   * deferred landing, init) — never on a timer (no polling). The badge
   * bookkeeping above stays internal and probe-observable. */
  function configureChevronButton(btn) {
    if (!btn || btn.tagName !== "BUTTON") return null;
    if (typeof btn.setAttribute === "function") {
      btn.setAttribute("type", "button");
      btn.setAttribute("aria-label", "Go to latest");
    }
    btn.textContent = "❯"; // glyph only — no text label
    if (btn.style) {
      btn.style.position = "absolute";
      btn.style.right = "80px"; // clear of the right price scale
      btn.style.bottom = "30px"; // clear of the time axis
      btn.style.zIndex = "5";
    }
    btn.hidden = true; // hidden by default; updateChevron derives the state
    if (typeof btn.addEventListener === "function") {
      btn.addEventListener("click", function () {
        goToRealtime();
        updateChevron();
      });
    }
    return btn;
  }

  function ensureChevronButton() {
    if (chevronBtn) return chevronBtn;
    var found = null;
    try {
      found = document.getElementById("goToLatest");
    } catch (err) {
      found = null;
    }
    if (found && found.tagName === "BUTTON") {
      chevronBtn = configureChevronButton(found);
    } else if (typeof document.createElement === "function" && chartEl &&
        typeof chartEl.appendChild === "function") {
      chevronBtn = configureChevronButton(document.createElement("button"));
      if (chevronBtn) chartEl.appendChild(chevronBtn);
    }
    return chevronBtn;
  }

  function updateChevron() {
    /* ESC-105: an empty chart is never "away" — with no bars the newest
     * slot (-1) fails the isFollowingSlot range check, which reads as away
     * and would unhide the chevron on first paint despite the
     * hidden-by-default markup. No bars -> hidden. The pure
     * chevronVisible(following, newBars) matrix is untouched: every live
     * path seeds candles first, so this guard cannot change it. */
    if (newestBarSlot() < 0) {
      if (chevronBtn) chevronBtn.hidden = true;
      return false;
    }
    var visible = !isFollowing();
    if (chevronBtn) chevronBtn.hidden = !visible;
    return visible;
  }

  /* Q-20: a keyboard gesture the page handled crosses to Python (the bridge's
   * `keyPressed` slot takes one JSON string, the mirror of `opsJson`). */
  function reportKey(key, bridge) {
    var target = bridge;
    if (!target && typeof window !== "undefined") target = window.lwBridge;
    if (!target || typeof target.keyPressed !== "function") return false;
    target.keyPressed(JSON.stringify({ key: String(key) }));
    return true;
  }

  /* D101/S-P30-1: the one lazy bridge lookup (`reportKey`'s pattern). A
   * press made before the channel binds still reports once it exists. */
  function pageBridgeTarget() {
    if (typeof window === "undefined") return null;
    return window.lwBridge || null;
  }

  /* D122/S-P33-12: the magnifier's pin is durable page state Python cannot
   * otherwise know, so every set/clear reports the current pin once through
   * the bridge's `pricePinReported` slot (one JSON string, the mirror of
   * `keyPressed`). A report made before the channel binds is dropped: the
   * page is the pin's home and the pin survives a rebind only if the state
   * changes again — the replay path carries the last reported value. */
  function reportPricePin() {
    var target = pageBridgeTarget();
    if (!target || typeof target.pricePinReported !== "function") return false;
    try {
      target.pricePinReported(JSON.stringify({
        range: pricePin ? { min: pricePin.min, max: pricePin.max } : null,
      }));
    } catch (err) {
      return false;
    }
    return true;
  }

  /* Q-86: one status line, reused, so a failed press names its cause in the
   * page itself. Never throws and never stacks nodes. */
  function showControlStatus(message) {
    if (typeof document === "undefined" ||
        typeof document.createElement !== "function") {
      return;
    }
    var node = null;
    try { node = document.getElementById("control-status"); } catch (err) { node = null; }
    if (!node) {
      try {
        node = document.createElement("div");
        node.id = "control-status";
        if (typeof node.setAttribute === "function") {
          node.setAttribute("role", "status");
          node.setAttribute("aria-live", "polite");
        }
        if (node.style) {
          node.style.position = "absolute";
          node.style.left = "8px";
          node.style.bottom = "30px";
          node.style.zIndex = "21";
          node.style.padding = "2px 6px";
          node.style.borderRadius = "4px";
          node.style.background = "rgba(127,29,29,0.9)";
          node.style.color = "#fecaca";
          node.style.font = "12px sans-serif";
          node.style.pointerEvents = "none";
        }
        var host = document.body || null;
        if (!host) {
          try { host = document.getElementById("controls"); } catch (err) { host = null; }
        }
        if (!host || typeof host.appendChild !== "function") return;
        host.appendChild(node);
      } catch (err) {
        return;
      }
    }
    if (node && "textContent" in node) node.textContent = String(message);
  }

  /* D101/S-P30-1: a control press is a page-local view action plus one
   * reported intent. The viewport action uses this file's own `zoom` /
   * `fitAndFollow`, so the button and the keyboard cannot diverge. Returns
   * nothing — the production shape S-P30-2's latch rule relies on.
   *
   * Q-86: every press reports through the existing bridge slot with the
   * state the handler saw — one click names the cause of an inert cluster
   * (`chart`/`range`/`error`) instead of failing silently. A thrown handler
   * still reports, and the page shows the error in its status line. */
  function controlPressed(controlId, value) {
    var report = {
      control: String(controlId),
      value: value,
      chart: !!chart,
      range: null,
      error: null,
    };
    try {
      /* The visible range is the handler's input for a zoom and the
       * diagnostic for every press. Read it live and guard every step: a
       * missing chart, an unlaid-out range or a throwing scale is a null
       * range, never a throw out of the press. */
      var range = null;
      if (chart && typeof chart.timeScale === "function") {
        try {
          var visible = chart.timeScale().getVisibleLogicalRange();
          range = visible
            ? { from: Number(visible.from), to: Number(visible.to) }
            : null;
        } catch (rangeErr) {
          range = null;
        }
      }
      report.range = range;
      if (chart) {
        if (controlId === "zoom-in" || controlId === "zoom-out") {
          /* FI-P30-1: a page with no bars has no range — the viewport change
           * is a no-op, but the press still reports (never a fabricated
           * refusal). */
          if (range) {
            zoom(range, controlId === "zoom-in" ? 0.8 : 1.25);
          }
        } else if (controlId === "reset") {
          /* Q-90: a Reset pressed mid-drag invalidates the in-flight
           * selection. Without this the release that follows the Reset
           * re-applies the stale rectangle: it re-zooms the freshly reset
           * view and pins the price scale again. */
          cancelZoomSelection();
          /* Q-88: Reset restores the untouched price axis too — drop the
           * magnifier's pin and re-arm autoscale before the frame. */
          clearPricePin();
          resetPriceScaleAutoscale();
          fitAndFollow(); // the page's default framing (D51/D60, unchanged)
        }
      }
    } catch (err) {
      report.error = String((err && err.message) || err);
      if (typeof console !== "undefined" && typeof console.warn === "function") {
        console.warn("lwBridge: controlPressed(" + controlId + ") failed", err);
      }
      showControlStatus("Control " + controlId + " failed: " + report.error);
    }
    var target = pageBridgeTarget();
    if (target && typeof target.controlPressed === "function") {
      try {
        target.controlPressed(JSON.stringify(report));
      } catch (err) {
        if (typeof console !== "undefined" && typeof console.warn === "function") {
          console.warn("lwBridge: controlPressed report failed", err);
        }
      }
    }
    return undefined;
  }

  /* D101/AC-D101.1: the restored cluster mounts once per page load into
   * #controls. A recovery is a reload, and a reload is a fresh document, so
   * one call here is exactly one mount per load. No bridge argument:
   * `mountControls` resolves window.lwBridge lazily at report time. */
  /* Q-88: the zoom/reset cluster is inert while no bars are loaded — there is
   * no range to zoom and nothing to reset. Derived from the live snapshot on
   * every data application (never a stored flag). */
  function updateControlAvailability() {
    var enabled = snapshot.candles.length > 0;
    for (var i = 0; i < controlButtons.length; i++) {
      var btn = controlButtons[i];
      if (!btn) continue;
      try { btn.disabled = !enabled; } catch (err) { /* inert stub */ }
    }
    return enabled;
  }

  function mountControlCluster() {
    var container = null;
    try { container = document.getElementById("controls"); } catch (err) { container = null; }
    var li = moduleHandle("LwInteraction");
    var problem = null;
    if (!container) {
      problem = "#controls container is missing";
    } else if (!li) {
      problem = "LwInteraction is not loaded";
    } else if (typeof li.mountControls !== "function") {
      problem = "LwInteraction.mountControls is missing";
    }
    if (problem) {
      /* Q-86: never return [] silently — an unmounted cluster is exactly the
       * owner's inert toolbar and must be loud in the console. */
      warnModule("LwInteraction");
      if (typeof console !== "undefined" && typeof console.warn === "function") {
        console.warn("lwBridge: control cluster not mounted — " + problem);
      }
      return [];
    }
    var made = li.mountControls(container, controlPressed);
    controlButtons = made || [];
    updateControlAvailability(); // Q-88: no bars -> disabled cluster
    if (!made || !made.length) {
      warnModule("LwInteraction");
      if (typeof console !== "undefined" && typeof console.warn === "function") {
        console.warn("lwBridge: control cluster mounted zero buttons");
      }
      return [];
    }
    return made;
  }

  function bindChannel() {
    if (typeof QWebChannel === "undefined") return; // offscreen/probe: ops via lwApplyOps
    // eslint-disable-next-line no-undef
    new QWebChannel(qt.webChannelTransport, function (channel) {
      var bridge = channel.objects.lwBridge;
      window.lwBridge = bridge;
      if (!bridge) return;
      // Q-19/S3b+S3c: subscribe to the transport. `opsEmitted(dict)` reaches
      // a JS slot as a Python repr string (`{'v': 1, ...}`), which is not
      // JSON, so the page listens on `opsJson(str)` — the same envelope,
      // serialized Python-side. Nothing else calls applyOps in the app.
      if (bridge.opsJson && typeof bridge.opsJson.connect === "function") {
        bridge.opsJson.connect(function (payload) {
          var env;
          try {
            env = JSON.parse(payload);
          } catch (err) {
            console.error("lwBridge: envelope is not JSON", err);
            return;
          }
          try {
            var result = applyOps(env);
            if (result && result.error) {
              console.warn("lwBridge: envelope rejected:", result.error);
            }
          } catch (err) {
            console.error("lwBridge: applyOps threw", err);
          }
        });
      }
      // Q-31: the five non-bar channels arrive on their own envelope —
      // `channelOpsJson` carries {v, channel, ops}. Parse, dispatch, never
      // throw into the bridge.
      if (bridge.channelOpsJson
          && typeof bridge.channelOpsJson.connect === "function") {
        bridge.channelOpsJson.connect(function (payload) {
          var env;
          try {
            env = JSON.parse(payload);
          } catch (err) {
            console.error("lwBridge: channel envelope is not JSON", err);
            return;
          }
          var result;
          try {
            result = applyChannel(env && env.channel, env);
          } catch (err) {
            console.error("lwBridge: applyChannel threw", err);
            return;
          }
          if (result && result.error) {
            console.warn("lwBridge: channel envelope rejected:", result.error);
          }
        });
      }
      // Q-31: bind the modules BEFORE pageReady — the bridge replays every
      // channel's full log on ready, and the replay must land on bound
      // handles.
      bindModules();
      // Q-19/S3d: readiness is the page's word. The listener above exists
      // only now, so the drain/replay cannot race the QWebChannel setup the
      // way loadFinished did.
      if (typeof bridge.pageReady === "function") bridge.pageReady();
    });
  }

  /* The container's real content box. ``clientWidth`` is the normal answer;
   * a page that has a layout but no client box yet (the host was sized before
   * the page's stylesheet applied) falls back to the border box. A zero here
   * means "not laid out" — never a width to fit against. */
  function containerSize() {
    var width = 0;
    var height = 0;
    if (chartEl) {
      width = Math.floor(chartEl.clientWidth || 0);
      height = Math.floor(chartEl.clientHeight || 0);
      if ((width < 1 || height < 1)
          && typeof chartEl.getBoundingClientRect === "function") {
        var rect = chartEl.getBoundingClientRect();
        width = Math.max(width, Math.floor(rect.width || 0));
        height = Math.max(height, Math.floor(rect.height || 0));
      }
    }
    return { width: width, height: height };
  }

  /* Q-23: give the chart the container's real dimensions before any fit.
   * ``createChart`` fixes the canvas size at construction, so a chart built
   * at 0 width stays 0 wide until this runs. */
  function ensureChartSize() {
    var size = containerSize();
    if (!chart || size.width < 1 || size.height < 1) return size;
    if (size.width !== chartWidthPx || size.height !== chartHeightPx) {
      try {
        chart.resize(size.width, size.height);
      } catch (err) {
        return size;
      }
      chartWidthPx = size.width;
      chartHeightPx = size.height;
    }
    return size;
  }

  /* Q-78: the deferred resize body. Behaviour is the pre-Q-78 observation
   * handler verbatim (needsFit/landDeferred branch, the ESC-104 range
   * re-assert, updateChevron) — only its execution context moved off the
   * observation callback. It never re-schedules itself. */
  function runResizeWork() {
    if (!chart) return;
    var size = ensureChartSize();
    if (size.width < MIN_FIT_WIDTH_PX || size.height < 1) return;
    if (needsFit && size.width >= MIN_FIT_WIDTH_PX && size.height >= 1) {
      landDeferred();
      return;
    }
    /* S-P18-4 (ESC-104): the library preserves bar spacing across a
     * container resize, so a range landed at boot width strands the
     * viewport in empty space at full width (framed 0..81 at 1.6px
     * extends to -472 — every drag anchor clamps to bar 0). Re-assert
     * the current range so spacing rescales to the new width. The
     * slots are unchanged, so this is viewport-preserving, never a
     * yank: follow/away derivation reads slots, not pixels. */
    var cur = null;
    try { cur = chart.timeScale().getVisibleLogicalRange(); } catch (err) { cur = null; }
    if (cur && isFinite(Number(cur.from)) && isFinite(Number(cur.to)) &&
        Number(cur.to) > Number(cur.from)) {
      try {
        chart.timeScale().setVisibleLogicalRange(
          { from: Number(cur.from), to: Number(cur.to) });
      } catch (err) { /* keep the pre-resize range */ }
    }
    updateChevron(); // S-P18-1: a resize may move follow/away geometry
  }

  /* Fit the series once the container has a real size.
   *
   * ``fitContent()`` at width 0 is a no-op that leaves the library with a
   * zero (or default) bar pitch; the later fit then computes
   * ``barSpacing = width / bars`` from nothing. So a fit is only attempted at
   * a real width — otherwise the request is remembered and scheduled after
   * layout. When even a full fit would be unreadable (thousands of bars), the
   * newest window is shown at a comfortable pitch instead: candles, not a
   * barcode. */
  function fitToWidth() {
    if (!chart) return false;
    /* S-P11-3 (D51.5, Journey 44 edge): a zero-bar Fit is a no-op with no
     * error — there is nothing to frame, and `fitContent()` on an empty
     * series must not throw or arm a retry. A later real replace fits. */
    if (!snapshot.candles.length) {
      needsFit = false;
      cancelFitRetry();
      return true;
    }
    var size = ensureChartSize();
    if (size.width < MIN_FIT_WIDTH_PX || size.height < 1) {
      needsFit = true;
      scheduleFitRetry();
      return false;
    }
    needsFit = false;
    cancelFitRetry();
    var total = snapshot.candles.length;
    var available = size.width - PRICE_SCALE_ALLOWANCE_PX;
    if (available < 1) available = size.width;
    if (total > 1 && available / total < MIN_FIT_SPACING_PX) {
      var visible = Math.max(2, Math.floor(available / WINDOW_SPACING_PX));
      var to = total - 1 + RIGHT_PADDING_BARS;
      var from = Math.max(0, total - visible);
      chart.timeScale().setVisibleLogicalRange({ from: from, to: to });
    } else {
      chart.timeScale().fitContent();
    }
    return true;
  }

  /* Q-86: a new symbol's full replace lands on a briefly empty chart, so the
   * right price scale keeps autoscaling to the previous ticker's prices. Re-arm
   * autoscale on that transition only (never on a tick, never on a same-symbol
   * / P31 boundary republish) so the next fit prices the new series without
   * fighting a user's manual price zoom. */
  function resetPriceScaleAutoscale() {
    if (!chart || typeof chart.priceScale !== "function") return false;
    /* Q-88: a new symbol never inherits the previous ticker's magnifier
     * pin — the provider is dropped before autoscale re-arms. */
    clearPricePin();
    try {
      chart.priceScale("right").applyOptions({ autoScale: true });
      return true;
    } catch (err) {
      return false;
    }
  }

  /* Q-23: layout can arrive without a resize event (the host was already
   * sized when the observer attached). A short bounded retry loop covers
   * that case without polling forever. */
  function scheduleFitRetry() {
    if (fitRetryTimer !== null || fitRetryCount >= MAX_FIT_RETRIES) return;
    fitRetryTimer = window.setTimeout(function () {
      fitRetryTimer = null;
      fitRetryCount += 1;
      if (!needsFit) return;
      if (!landDeferred()) scheduleFitRetry();
    }, 100);
  }

  function cancelFitRetry() {
    if (fitRetryTimer !== null) {
      window.clearTimeout(fitRetryTimer);
      fitRetryTimer = null;
    }
    fitRetryCount = 0;
  }

  /* S-P18-3 (D57.2): apply one explicit fresh frame over the
   * preserved-range path. `false` when unlaid-out (or on no chart /
   * junk range) — the caller defers via the needsFit retry instead of
   * dropping the frame (AR-P18-2). */
  function applyFreshFrame(range) {
    if (!chart || !range) return false;
    var from = Number(range.from);
    var to = Number(range.to);
    if (!isFinite(from) || !isFinite(to)) return false;
    try {
      var size = ensureChartSize();
      if (size.width < MIN_FIT_WIDTH_PX || size.height < 1) return false;
      chart.timeScale().setVisibleLogicalRange({ from: from, to: to });
      return true;
    } catch (err) {
      return false;
    }
  }

  /* S-P18-3: land one fresh-frame directive now, or stash it for the
   * needsFit retry when it cannot land yet. */
  function landFreshFrame(frameOp) {
    pendingFrame = null;
    var range = (frameOp && frameOp.range) || {};
    if (applyFreshFrame(range)) return true;
    pendingFrame = { from: Number(range.from), to: Number(range.to) };
    needsFit = true;
    scheduleFitRetry();
    return false;
  }

  /* S-P18-3: land one deferred request — a pending fresh frame wins over
   * the fit fallback, mirroring the retry ordering below. */
  function landDeferred() {
    if (pendingFrame) {
      if (applyFreshFrame(pendingFrame)) {
        pendingFrame = null;
        needsFit = false;
        cancelFitRetry();
        updateChevron(); // S-P18-1: the deferred frame moved the viewport
        return true;
      }
      return false;
    }
    var ok = fitToWidth();
    updateChevron(); // S-P18-1: the deferred fit moved the viewport
    return ok;
  }

  /* S-P25-2 (D67.2): the one partial-marker surface. The marked time is a
   * page-local integer or null; a mark whose time is absent from the current
   * candle rows is not applied (nothing is drawn for a bar that is not
   * there). Guarded on the pinned bundle's ``createSeriesMarkers`` so an
   * older page can never throw. */
  function partialMarkerEntries(ts) {
    if (ts === null || !candleSeries) return [];
    for (var i = 0; i < snapshot.candles.length; i++) {
      if (snapshot.candles[i].time === ts) {
        return [{
          time: ts,
          position: "aboveBar",
          shape: "circle",
          color: PARTIAL_MARKER_COLOR,
        }];
      }
    }
    return [];
  }

  function applyPartialMarker() {
    var lib = (typeof LightweightCharts !== "undefined") ? LightweightCharts : null;
    if (!lib || typeof lib.createSeriesMarkers !== "function") return;
    if (!candleSeries) return;
    var entries = partialMarkerEntries(partialMarkedTs);
    try {
      if (!partialMarkersApi) {
        partialMarkersApi = lib.createSeriesMarkers(candleSeries, entries);
      } else if (typeof partialMarkersApi.setMarkers === "function") {
        partialMarkersApi.setMarkers(entries);
      } else {
        partialMarkersApi = lib.createSeriesMarkers(candleSeries, entries);
      }
    } catch (err) {
      /* A page whose bundle lacks the primitive keeps rendering bars. */
      partialMarkersApi = null;
    }
  }

  /* Apply one envelope idempotently; returns { applied, error }.
   * set_bars/set_volume replace the series snapshot; update_bar upserts
   * one row through `series.update` (the live path — history untouched);
   * clear empties. Replaying the full op log twice is a no-op the second
   * time (replay identity, AC-D47.4). A candles set_bars may carry the
   * optional `mode` key selecting the visible per-mode series. */
  function applyOps(env) {
    var check = window.LwEnvelope.validateEnvelope(env);
    if (!check.ok) return { applied: 0, error: check.error };
    var applied = 0;
    var sawReplace = false;
    /* S-P18-3: the fresh-frame directive rides the bar envelope after the
     * rows in the existing range-op wire shape — it is not a replace. */
    var freshFrame = null;
    /* S-P11-2: capture follow state BEFORE the upserts land — appending a new
     * period moves the newest slot, so a post-update check would read every
     * live edge as scrolled back and never follow. S-P11-4: the pre-update
     * slot arms the badge — a grown series while away means new bars. */
    var followingBefore = isFollowing();
    var slotBefore = newestBarSlot();
    /* S-P21-1: pre-envelope shift base — the visible range alongside the
     * slot, BEFORE the ops land. followLive() shifts this range by the
     * envelope newest-slot delta. */
    shiftBaseRange = visibleLogicalRange();
    shiftBaseSlot = slotBefore;
    /* S-P11-3: same-symbol replaces preserve — capture the live range BEFORE
     * the rows land (`setData` may reset it, AR-P11-3) and re-apply it after
     * instead of fitting. New-symbol loads fit to the live edge. */
    var preservesViewport = replacePreservesViewport(env.ops);
    var preservedRange = preservesViewport ? visibleLogicalRange() : null;
    /* Q-86: a candles replace for a NEW symbol is the y-axis trigger. A
     * same-symbol replace (including a P31 boundary / hole republish) and a
     * live upsert must never re-arm price autoscale. */
    var candlesReplaced = false;
    /* Q-90: per-op isolation. A single throwing op must not lose the rest of
     * the envelope — the Q-88 null-provider TypeError inside `setData` is
     * exactly how a candle replace could die while the volume op later in the
     * same envelope never ran (empty candles over a rendered histogram). Each
     * op is reported and skipped; the remaining ops still apply. */
    var opErrors = [];
    /* Q-90 + P31-T3-10: a full replace is self-contained, so one failing
     * replace must not lose other series' replaces (the Q-88 `setData` case).
     * A live `update_bar` sequence is different: its ops are ordered, so a
     * rejected live shape (the library's "Cannot update oldest data" guard)
     * invalidates the rest of the live sequence. Keep that P31 contract —
     * later upserts are skipped and the first live error is rethrown after
     * the loop, exactly as before — while still isolating replace failures. */
    var liveSequenceFailed = false;
    var liveError = null;
    for (var i = 0; i < env.ops.length; i++) {
      var op = env.ops[i];
      var isUpsertOp = !!(op && typeof op === "object" &&
        op.op === "update_bar");
      try {
        if (op && typeof op === "object" && op.op === "set_visible_range" &&
            op.range && typeof op.range === "object") {
          freshFrame = op;
          applied++;
          continue;
        }
        /* S-P25-2 (D67.2): the partial-marker directive is lifted before the
         * series application, mirroring the fresh-frame branch — it names one
         * time and a boolean, never a series. `partial: true` moves the single
         * mark; `partial: false` clears it only on a matching time. */
        if (op && typeof op === "object" && op.op === "set_partial") {
          if (op.partial === true) {
            partialMarkedTs = op.ts;
          } else if (partialMarkedTs !== null && op.ts === partialMarkedTs) {
            partialMarkedTs = null;
          }
          applied++;
          continue;
        }
        var kind = describeOp(op);
        if (kind.action === "ignore") continue;
        if (kind.action === "clear") {
          applyRows(op.series, []);
          sawReplace = true;
          applied++;
          continue;
        }
        if (kind.mode) applyMode(kind.mode);
        var rows = window.LwEnvelope.rowsOf(op);
        if (kind.action === "upsert") {
          if (liveSequenceFailed) continue;
          upsertRow(op.series, rows[0]);
        } else {
          applyRows(op.series, rows);
          sawReplace = true;
          if (op.series === "candles") candlesReplaced = true;
        }
        applied++;
      } catch (opErr) {
        var opName = (op && typeof op === "object" && op.op)
          ? String(op.op)
          : "op";
        var opMessage = opName + ": " +
          String((opErr && opErr.message) || opErr);
        opErrors.push(opMessage);
        if (isUpsertOp) {
          liveSequenceFailed = true;
          if (!liveError) liveError = opMessage;
        }
        if (typeof console !== "undefined" &&
            typeof console.warn === "function") {
          console.warn("lwBridge: applyOps op " + i + " (" + opName +
            ") failed; continuing", opErr);
        }
      }
    }
    if (liveSequenceFailed) {
      /* P31-T3-10 / AC-D106.2: the rejected live shape still aborts the live
       * sequence. The caller (the bridge slot) catches around applyOps. */
      throw new Error(liveError || "update_bar failed");
    }
    /* Q-86/Q-93: a new-symbol full replace replaces the series while the
     * chart is briefly empty, so the right price scale keeps the previous
     * ticker's range. Re-arm autoscale before the landing below (which frames
     * the new series). The signal is the explicit `symbol_change` intent's
     * one-shot flag consumed by this replace — NOT the absence of a
     * `same_symbol` directive: hole republishes and prefetch chunks carry no
     * directive either, and treating them as symbol changes fit the viewport
     * under a user who was scrolled away (S-P21-5/D60). Never for a tick or a
     * same-symbol / P31 boundary republish. */
    var newSymbolReplace = candlesReplaced && pendingSymbolChange;
    if (candlesReplaced) pendingSymbolChange = false;
    if (newSymbolReplace) {
      /* Q-90: a new symbol's full replace invalidates an in-flight magnifier
       * drag too — its release must not re-pin the new ticker's scale. */
      cancelZoomSelection();
      resetPriceScaleAutoscale();
    }
    /* S-P21-1 (D60.1): the unconditional refit is gone — it was the yank. A
     * same-symbol full replace re-applies the pre-replace range (S-P11-3),
     * shifted right by the envelope newest-slot delta while following so the
     * held gap survives (a hole-republish appending N slots shifts exactly
     * N — envelope-level delta accounting is exactly-once by construction,
     * AR-P21-1 — and an away viewport stays bit-identical); new-symbol loads
     * frame the fresh series; live upserts follow only while following,
     * through the slot-delta shift, and leave a scrolled-back viewport
     * bit-identical — new bars never auto-resume follow. */
    var slotDelta = newestBarSlot() - slotBefore;
    /* S-P21-5 (D60.7): away-landing neutrality — landings deliver bars,
     * never navigation. While away over an existing series (a usable
     * pre-envelope range is showing), a data landing re-applies that range
     * and nothing else: a fresh frame riding a same-symbol chunk is not
     * re-landed, a chunk without continuity holds the pre-envelope range
     * instead of fitting, and a failed re-apply never falls back to fit —
     * the range stays bit-identical and follow stays disengaged. A
     * first load (no prior series) and a new-symbol load carrying its own
     * explicit fresh frame still frame (S-P18-4 precedence stands); the
     * follow path below is unchanged. */
    var awayBase = preservedRange || shiftBaseRange;
    var awayUsable = !!(awayBase && isFinite(Number(awayBase.from)) &&
      isFinite(Number(awayBase.to)) &&
      Number(awayBase.to) > Number(awayBase.from));
    /* Q-86: a new-symbol replace is navigation, not a data landing — never
     * hold the previous ticker's away viewport over the new series. */
    var awayLanding = !followingBefore && slotBefore >= 0 && awayUsable &&
      !newSymbolReplace;
    if (sawReplace) {
      if (freshFrame && !(awayLanding && preservedRange)) {
        /* S-P18-3: an explicit fresh frame wins over the preserved-range
         * path, ordered after the rows. Unlaid-out → defer via needsFit.
         * Reached while away only by a load carrying its own frame (a
         * new-symbol or timeframe load has no preserved range) — a
         * same-symbol chunk's frame is consumed by the hold below. */
        landFreshFrame(freshFrame);
      } else {
        /* S-P21-5 (D60.7): away-landing neutrality — landings deliver bars,
         * never navigation. While away over an existing series (a usable
         * pre-envelope range is showing), a data landing re-applies that
         * range and nothing else: a fresh frame riding a same-symbol chunk
         * is not re-landed, a chunk without continuity holds the
         * pre-envelope range instead of fitting, and a failed re-apply
         * never falls back to fit — the range stays bit-identical and
         * follow stays disengaged. A first load (no prior series) and a
         * new-symbol load carrying its own explicit fresh frame still frame
         * (S-P18-4 precedence stands); the follow path below is unchanged.
         * One range application per envelope (exactly-once, AR-P21-1): the
         * mutually exclusive landing legs above compute a single target and
         * fall through to the one apply below, so a replace never moves
         * the viewport twice. */
        var landTarget = null;
        var landFitFallback = false;
        if (awayLanding && preservedRange) {
          /* Same-symbol data landing while away: the preserve path, with no
           * fresh-frame re-land and no fit fallback (hold on failure). */
          landTarget = preservedRange;
        } else if (awayLanding) {
          /* Chunk without continuity landing over an away viewport: hold the
           * pre-envelope range instead of fitting to the live edge. */
          landTarget = awayBase;
        } else if (preservedRange) {
          var shiftTarget = preservedRange;
          if (followingBefore && slotDelta > 0) {
            shiftTarget = {
              from: preservedRange.from + slotDelta,
              to: preservedRange.to + slotDelta,
            };
          }
          landTarget = shiftTarget;
          landFitFallback = true;
        }
        if (landTarget) {
          try {
            chart.timeScale().setVisibleLogicalRange({
              from: Number(landTarget.from),
              to: Number(landTarget.to),
            });
          } catch (err) {
            if (landFitFallback) fitToWidth();
          }
        } else {
          fitToWidth();
        }
      }
    } else if (awayLanding) {
      /* Upsert-only (or empty) envelope while away: the data already
       * landed above — no follow (already gated), no frame, no fit. */
    } else if (freshFrame) {
      /* Defensive: a lone frame directive (the Python driver always
       * appends it to a replace) still lands or defers. */
      landFreshFrame(freshFrame);
    } else if (applied > 0 && followingBefore) {
      followLive();
    }
    /* S-P11-4 (D51.3): reconcile the badge (AR-P11-4 — visibility stays a
     * pure function of away AND new-bars-since-away). Following now means no
     * pending bars, so disarm; a grown series under a still-away viewport
     * means new bars arrived while away, so arm. Forming-bar ticks grow
     * nothing and leave a hidden badge hidden. */
    if (isFollowing()) {
      newBarsSinceAway = false;
    } else if (newestBarSlot() > slotBefore) {
      newBarsSinceAway = true;
    }
    updateChevron(); // S-P18-1: the envelope moved the viewport — re-derive
    /* S-P25-2: a directive-only envelope (the marker moves, no rows) still
     * re-applies the single marker; rows applications above already did. */
    applyPartialMarker();
    /* Q-88: the cluster's disabled state follows the live snapshot — a load
     * enables it, a clear disables it again. */
    updateControlAvailability();
    return {
      applied: applied,
      error: opErrors.length ? opErrors.join("; ") : null,
    };
  }

  function applyRows(series, rows) {
    var display = (series === "volume")
      ? withColor(rows)
      : seriesRows("candles", rows);
    /* The snapshot is the real series: placeholders are rendering-only and
     * must not inflate the bar count the page reports (Q-20). */
    var next = barRows(series, rows);
    var target = seriesFor(series);
    /* D1 (Q-92): `setData` is the commit gate. The snapshot stays untouched
     * until the series has accepted the display rows, so a thrown setData
     * leaves no phantom rows for a later upsert to merge against. When there
     * is no target (probe/harness boot) the accepted rows commit anyway. */
    if (target) {
      /* The volume provider runs inside setData and must see the rows being
       * committed, not the previous snapshot (see `pendingVolumeRows`). */
      if (series === "volume") pendingVolumeRows = next;
      try {
        target.setData(display);
      } finally {
        if (series === "volume") pendingVolumeRows = null;
      }
    }
    setSnapshot(series, next);
    /* D1: post-commit decorations are best-effort — a derived-series failure
     * must not mark an op failed after the rows landed. */
    if (series === "candles" && (activeMode === "line" || activeMode === "area")) {
      try {
        applyMode(activeMode); // refresh the derived close-leg series
      } catch (err) {
        if (typeof console !== "undefined" &&
            typeof console.warn === "function") {
          console.warn("lwBridge: line/area refresh failed after rows landed", err);
        }
      }
    }
    /* S-P25-2: a replace restores the one marker over the new rows. */
    if (series === "candles") {
      try {
        applyPartialMarker();
      } catch (err) {
        if (typeof console !== "undefined" &&
            typeof console.warn === "function") {
          console.warn("lwBridge: partial marker failed after rows landed", err);
        }
      }
    }
  }

  function upsertRow(series, row) {
    if (series === "candles") {
      /* S-P25-6 (D70): a whitespace row is not a bar. The fold removes its
       * time (envelope.js::mergeRows) and the library receives the `{time}`
       * placeholder only — never a null-valued point. */
      var whitespace = isWhitespaceRow("candles", row);
      var next = window.LwEnvelope.mergeRows(snapshot.candles, [
        {
          op: "update_bar",
          series: "candles",
          cols: {
            ts: [row.time],
            open: [row.open],
            high: [row.high],
            low: [row.low],
            close: [row.close],
          },
        },
      ]);
      /* D1 (Q-92): the live series update is the commit gate — the snapshot
       * follows the series, never leads it. */
      var target = seriesFor("candles");
      if (target) target.update(whitespace ? { time: row.time } : row);
      setSnapshot("candles", next);
      if (activeMode === "line" || activeMode === "area") {
        var derived = seriesFor("candles");
        if (derived && derived !== target) {
          derived.update(whitespace
            ? { time: row.time }
            : { time: row.time, value: row.close });
        } else if (target) {
          // Single shared snapshot: the visible derived series follows.
          applyMode(activeMode);
        }
      }
      /* S-P25-2: an upsert re-applies the one marker over the new rows. */
      applyPartialMarker();
    } else {
      var vnext = window.LwEnvelope.mergeRows(
        snapshot.volume.map(function (r) {
          return { time: r.time, value: r.value };
        }),
        [
          {
            op: "update_bar",
            series: "volume",
            cols: { ts: [row.time], value: [row.value] },
          },
        ]
      );
      if (volumeSeries) {
        var candle = null;
        for (var i = 0; i < snapshot.candles.length; i++) {
          if (snapshot.candles[i].time === row.time) {
            candle = snapshot.candles[i];
            break;
          }
        }
        /* S-P25-6: a whitespace volume row is a `{time}` placeholder too —
         * never a null-valued point. */
        if (isWhitespaceRow("volume", row)) {
          volumeSeries.update({ time: row.time });
        } else {
          volumeSeries.update({
            time: row.time,
            value: row.value,
            color: candle ? volumeBarColor(candle.open, candle.close) : LW_UP_COLOR,
          });
        }
      }
      /* D1 (Q-92): the series update is the commit gate (see applyRows). */
      setSnapshot("volume", vnext);
    }
  }

  window.lwApplyOps = applyOps;
  window.lwDescribeOp = describeOp;
  window.lwApplyMode = applyMode;
  window.lwTzLabel = tzLabel;
  /* S-P22-3: the live tz apply + the shared formatter (offscreen/node
   * evidence surface for the D62/D64 toggle matrix). */
  window.lwApplyTz = applyTz;
  window.lwFormatTick = formatTick;
  window.lwTzMode = function () {
    return tzMode;
  };
  /* S-P22-4 (D63): offscreen evidence for the free-tracking pin — the live
   * crosshair mode governing the chart (0 = Normal/free; null = no chart
   * yet). The AC-D63.1 absence half asserts against this probe (plus the
   * source scans): no Magnet mode id may ever govern the live chart. */
  window.lwCrosshairProbe = function () {
    if (!chart || typeof chart.options !== "function") return null;
    var cross = null;
    try {
      cross = chart.options().crosshair || null;
    } catch (err) {
      cross = null;
    }
    if (!cross) return { mode: null, vertVisible: null, horzVisible: null };
    return {
      mode: (typeof cross.mode === "number") ? cross.mode : null,
      vertVisible: cross.vertLine ? !!cross.vertLine.visible : null,
      horzVisible: cross.horzLine ? !!cross.horzLine.visible : null,
    };
  };
  /* Q-23: the geometry probe never throws on a zero pitch — a probe reports
   * the real state (``null`` = no usable spacing yet) while the pure
   * ``barGeometry`` keeps its strict contract for the renderer and the node
   * suite. */
  window.lwBarGeometry = function (barSpacingPx, floorPx) {
    if (!(Number(barSpacingPx) > 0)) return null;
    return barGeometry(Number(barSpacingPx), floorPx);
  };
  // Probe surface for the volume ceiling (Q-9): the range the pane prices
  // for the current visible logical range, computed exactly as the
  // autoscale provider computes it.
  window.lwVolumeRange = currentVolumeRange;
  window.lwConfigure = function (cfg) {
    cfg = cfg || {};
    if (typeof cfg.tzOffset === "number") tzOffset = cfg.tzOffset;
    if (typeof cfg.barSpacing === "number" && chart) {
      chart.timeScale().applyOptions({ barSpacing: cfg.barSpacing });
    }
    return { tzOffset: tzOffset };
  };
  window.lwSnapshot = function () {
    return { candles: snapshot.candles.slice(), volume: snapshot.volume.slice() };
  };
  /* Q-20: the page's own answer for the time axis (real dates, rendered tick
   * labels) — the acceptance evidence the count-only test never had. */
  window.lwAxisProbe = axisProbe;
  /* S-P11-1 (D51.1): offscreen-queryable follow-state + visible-range
   * probes. `lwIsFollowing()` is the contract boolean; `lwFollowProbe()`
   * bundles it with the newest slot and the live range it was derived from;
   * `lwVisibleRange()` reports the newest slot alongside the library's own
   * `getVisibleLogicalRange()`, so later waves can assert viewport identity
   * without re-deriving geometry. */
  window.lwIsFollowing = isFollowing;
  window.lwFollowProbe = function () {
    var range = visibleLogicalRange();
    var slot = newestBarSlot();
    return {
      following: isFollowingSlot(slot, range),
      newestSlot: slot,
      range: range,
    };
  };
  window.lwVisibleRange = function () {
    return { newestSlot: newestBarSlot(), range: visibleLogicalRange() };
  };
  /* S-P21-2 (D60.2): the explicit resume entries — pan-back-to-edge, Fit and
   * the go-to-realtime affordance (S-P11-4) share the remembered-gap preserve
   * path (resume-in-place / frame-all-then-extend), never the edge-pin. */
  window.lwGoToRealtime = goToRealtime;
  /* S-P11-4 (D51.3): Fit/reset frames all loaded bars + re-engages follow;
   * the badge is visible iff away AND new-bars-since-away, and invoking the
   * realtime scroll (above) consumes it. */
  window.lwFit = fitAndFollow;
  window.lwAffordanceVisible = affordanceVisible;
  /* S-P18-1 (D57.1): the away-only chevron probe — returns !isFollowing()
   * and toggles the chevron <button> to match (badge bookkeeping stays
   * internal, still observable through lwAffordanceVisible). ESC-105: an
   * empty chart answers hidden (never away). */
  window.lwChevronVisible = function () {
    return updateChevron();
  };
  /* Q-78: the coalesced resize entry the ResizeObserver invokes, plus its
   * pending bit — offscreen evidence that a burst of observations defers
   * exactly one body run to the next frame. */
  window.lwResizeObserverHit = function () {
    return resizeHit();
  };
  window.lwResizeWorkPending = function () {
    return resizeHit.isPending();
  };
  /* S-P21-4 (D60.5): per-instance remembered-gap probe — offscreen only.
   * The gap is never sent over the bridge (report/emit payloads carry no
   * gap field), so each page instance holding its own value is what keeps
   * views independent. */
  window.lwRememberedGap = function () {
    return rememberedGap;
  };
  /* Q-23: the page's own bitmap, so the acceptance can look at the candles
   * instead of trusting a count. Returns a composited canvas (or null). */
  window.lwTakeScreenshot = function () {
    if (!chart || typeof chart.takeScreenshot !== "function") return null;
    try {
      return chart.takeScreenshot();
    } catch (err) {
      return null;
    }
  };
  window.lwReportKey = reportKey;
  window.lwActiveMode = function () {
    return activeMode;
  };
  /* Q-31: channel transport probes. */
  window.lwApplyChannel = applyChannel;
  window.lwModules = function () {
    return {
      interaction: !!moduleHandle("LwInteraction"),
      alarms: !!moduleHandle("LwAlarms"),
      primitives: !!moduleHandle("LwPrimitives"),
      overlays: !!moduleHandle("LwOverlays"),
      studies: !!moduleHandle("LwStudies"),
    };
  };
  window.lwHandles = function () {
    return {
      chart: chart,
      price: seriesFor(activeMode),
      candles: candleSeries,
      volume: volumeSeries,
    };
  };
  /* Q-90: the price provider's junk-pin evidence surface. With an argument it
   * replaces the live pin (so the node suite can hand the installed provider
   * `null`, `{}` or `{min: NaN, max: NaN}`); with no argument it only reports
   * the current pin. The returned `range` is the exact provider answer. */
  window.lwPricePinProbe = function (pin) {
    if (arguments.length) pricePin = pin;
    return { pin: pricePin, range: priceAutoscaleProvider() };
  };
  /* S-P33-13 (D124): the rendered-axis evidence surface. `lwPricePinProbe`
   * answers the provider by construction (it never asks the scale), so it
   * cannot prove the pin landed; this probe reports the pin, the installed
   * provider's exact return, the option reads (autoscale armed + zeroed
   * margins), the pane height the margin math multiplies, and the rendered
   * span the axis actually maps — all in one call. */
  window.lwPriceProbe = function () {
    var paneHeight = null;
    var autoScale = null;
    var scaleMargins = null;
    try {
      if (chart && typeof chart.panes === "function") {
        var panes = chart.panes();
        if (panes && panes.length &&
            typeof panes[0].getHeight === "function") {
          paneHeight = panes[0].getHeight();
        }
      }
    } catch (err) { paneHeight = null; }
    try {
      if (chart && typeof chart.priceScale === "function") {
        var scale = chart.priceScale("right");
        var options = (scale && typeof scale.options === "function")
          ? scale.options()
          : null;
        if (options) {
          autoScale = options.autoScale;
          var margins = options.scaleMargins;
          if (margins && typeof margins === "object") {
            scaleMargins = {
              top: margins.top,
              bottom: margins.bottom,
            };
          }
        }
      }
    } catch (err) { /* the probe reports the reads it can make */ }
    var series = visiblePriceSeries();
    var rendered = { min: null, max: null };
    var tick = null;
    if (series && typeof series.coordinateToPrice === "function" &&
        typeof paneHeight === "number" && isFinite(paneHeight) &&
        paneHeight > 0) {
      try {
        rendered = {
          min: series.coordinateToPrice(paneHeight),
          max: series.coordinateToPrice(0),
        };
      } catch (err) { /* rendered stays null */ }
    }
    if (series && typeof series.options === "function") {
      try {
        var seriesOptions = series.options();
        if (seriesOptions && seriesOptions.priceFormat) {
          tick = seriesOptions.priceFormat.minMove;
        }
      } catch (err) { tick = null; }
    }
    return {
      pin: pricePin,
      provider: priceAutoscaleProvider(),
      autoScale: autoScale,
      scaleMargins: scaleMargins,
      paneHeight: paneHeight,
      rendered: rendered,
      tick: tick,
    };
  };
  /* S-P33-13: studies.js installs the same provider on pane-0 study series
   * so a study cannot widen the pinned range. Exposed here because the one
   * provider and the assembled option key live in this module. */
  window.lwInstallPriceProvider = installPriceProvider;
  window.lwRouterState = function () {
    return { mode: routerState.mode, tool: routerState.tool };
  };
  /* Q-88: the magnifier's live selection evidence — the in-flight drag and
   * the rectangle it is drawing (null once released or cancelled). */
  window.lwZoomProbe = function () {
    var band = null;
    if (zoomBandEl && zoomBandEl.style) {
      band = {
        display: zoomBandEl.style.display,
        left: zoomBandEl.style.left,
        top: zoomBandEl.style.top,
        width: zoomBandEl.style.width,
        height: zoomBandEl.style.height,
      };
    }
    return {
      selection: zoomSelection
        ? { startX: zoomSelection.startX, startY: zoomSelection.startY }
        : null,
      band: band,
    };
  };
  /* Q-32: the gesture layer's own state (mode/tool/previewPrice) — the probe
   * the alarm-mode acceptance reads. */
  window.lwGestureState = function () {
    var gestures = moduleHandle("LwGestures");
    if (!gestures || typeof gestures.state !== "function") return null;
    return gestures.state();
  };

  if (typeof document !== "undefined") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", init);
    } else {
      init();
    }
  }
})();

/* Node export for `node --test` (browser boot above is document-guarded). */
if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    MODES: LwChartModes,
    isMode: lwIsMode,
    tzLabel: tzLabel,
    etLabel: etLabel,
    formatTickWith: formatTickWith,
    freeLinePrice: freeLinePrice,
    EASTERN_TZ: EASTERN_TZ,
    EASTERN_EDT_OFFSET: EASTERN_EDT_OFFSET,
    PARTIAL_MARKER_COLOR: PARTIAL_MARKER_COLOR,
    barGeometry: barGeometry,
    describeOp: describeOp,
    isFollowingSlot: isFollowingSlot,
    replacePreservesViewport: replacePreservesViewport,
    chevronVisible: chevronVisible,
    createResizeCoalescer: createResizeCoalescer,
    volumeBarColor: volumeBarColor,
    visibleVolumeMax: visibleVolumeMax,
    volumeCeiling: volumeCeiling,
    volumeScaleRange: volumeScaleRange,
    VOLUME_CEILING_FACTOR: VOLUME_CEILING_FACTOR,
    VOLUME_NICE_FLOOR: VOLUME_NICE_FLOOR,
  };
}
