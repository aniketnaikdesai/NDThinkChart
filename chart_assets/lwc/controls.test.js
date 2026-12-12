// controls.test.js — D101 page-glue suite (P30-01).
//
// Boots the REAL chart.js + interaction.js against this file's own minimal
// stub document (no npm, no network, no jsdom) and drives the restored
// control cluster end to end: init mounts it once, a zoom click moves the
// page's own viewport exactly once and reports once, Reset re-frames a
// panned series, and the interaction channel's durable mode op drives the
// magnifier's latch.
//
// The shipped chart.test.js harness is deliberately NOT touched (AR-P30-7):
// this file builds a per-id element map instead of that suite's one shared
// fake element.

const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");

const HTML = readFileSync(path.join(__dirname, "chart.html"), "utf8");
const PAGE_WIDTH = 400;
const PAGE_HEIGHT = 300;
const PRICE_SCALE_ALLOWANCE_PX = 70; // chart.js:410

// ── stub environment ────────────────────────────────────────────────────────

function fakeButton() {
  const attrs = {};
  const listeners = {};
  return {
    tagName: "BUTTON",
    id: "",
    textContent: "",
    hidden: false,
    disabled: false,
    style: {},
    setAttribute(name, value) {
      attrs[name] = String(value);
    },
    getAttribute(name) {
      return Object.prototype.hasOwnProperty.call(attrs, name)
        ? attrs[name]
        : null;
    },
    addEventListener(type, fn) {
      (listeners[type] = listeners[type] || []).push(fn);
    },
    click() {
      (listeners.click || []).forEach((fn) => fn({ type: "click" }));
    },
    fire(type, ev) {
      (listeners[type] || []).forEach((fn) => fn(ev || {}));
    },
  };
}

function recordingBridge() {
  const calls = { controlPressed: [], zoomRefused: [], keyPressed: [] };
  return {
    calls,
    controlPressed(payload) {
      calls.controlPressed.push(JSON.parse(payload));
    },
    zoomRefused(payload) {
      calls.zoomRefused.push(JSON.parse(payload));
    },
    keyPressed(payload) {
      calls.keyPressed.push(JSON.parse(payload));
    },
  };
}

// One page load: a fresh document, fake library tree and the real glue.
function boot() {
  const scale = { range: null, count: 0 };
  const calls = { range: [], fitContent: 0 };
  const els = {};

  // Q-86: the right price scale is a small model of the reported defect: it
  // holds its range while autoscale is off (a user's price zoom does that),
  // and the page must re-arm it on a new-symbol replace. `setRows` prices the
  // visible series only while autoscale is on.
  const rightScale = {
    autoScale: true,
    range: null,
    calls: [],
    lastRows: [],
    /* S-P33-13 (D124): the real `options()` answer is the LIVE internal
     * object. Expose the same `scaleMargins` reference and mutate it in
     * `applyOptions`, so saving the reference instead of a copy fails the
     * clear/restore assertions. */
    scaleMargins: { top: 0.2, bottom: 0.1 },
    options() {
      return { autoScale: this.autoScale, scaleMargins: this.scaleMargins };
    },
    setRows(rows) {
      this.lastRows = (rows || []).filter((row) => row &&
        (typeof row.close === "number" || typeof row.high === "number" ||
          typeof row.low === "number"));
      if (this.autoScale) this.recompute();
    },
    recompute() {
      let lo = Infinity;
      let hi = -Infinity;
      for (const row of this.lastRows) {
        const low = Number(row.low !== undefined ? row.low : row.close);
        const high = Number(row.high !== undefined ? row.high : row.close);
        if (isFinite(low)) lo = Math.min(lo, low);
        if (isFinite(high)) hi = Math.max(hi, high);
      }
      this.range = (lo !== Infinity && hi !== -Infinity)
        ? { min: lo, max: hi }
        : null;
    },
    applyOptions(options) {
      this.calls.push(options);
      if (options && options.autoScale === true) {
        this.autoScale = true;
        this.recompute();
      } else if (options && options.autoScale === false) {
        /* A user's manual price zoom still freezes the scale. The magnifier
         * pin no longer does this (P33/D124 keeps autoscale armed). */
        this.autoScale = false;
      }
      if (options && options.scaleMargins) {
        this.scaleMargins.top = Number(options.scaleMargins.top);
        this.scaleMargins.bottom = Number(options.scaleMargins.bottom);
      }
    },
  };

  function series(kind) {
    return {
      _rows: [],
      _kind: kind,
      // Q-88: the magnifier pins a price range through this provider; the
      // stub records the last one so the regression can read it back.
      _autoscaleProvider: null,
      setData(rows) {
        this._rows = rows;
        scale.count = rows.length;
        scale.range = rows.length
          ? { from: 0, to: rows.length - 1 }
          : null;
        if (kind === "price") rightScale.setRows(rows);
      },
      update(row) {
        const last = this._rows.length
          ? this._rows[this._rows.length - 1].time
          : null;
        if (row && (last === null || row.time > last)) {
          this._rows.push(row);
          scale.count = this._rows.length;
        } else if (row && last !== null && row.time === last) {
          this._rows[this._rows.length - 1] = row;
        }
        if (kind === "price") rightScale.setRows(this._rows);
      },
      // Q-88: pane-local pixel -> price. The regression drags y 100..200 for
      // a 104..103 band (strictly inside the seeded 99.75..106.15 prices).
      coordinateToPrice(y) {
        return kind === "price" ? 105 - Number(y) / 100 : Number(y);
      },
      applyOptions(options) {
        if (options && Object.prototype.hasOwnProperty.call(
          options, "autoscaleInfoProvider")) {
          this._autoscaleProvider = options.autoscaleInfoProvider;
        }
      },
    };
  }

  const timeScale = {
    getVisibleLogicalRange() {
      return scale.range
        ? { from: scale.range.from, to: scale.range.to }
        : null;
    },
    setVisibleLogicalRange(range) {
      scale.range = { from: Number(range.from), to: Number(range.to) };
      calls.range.push({ from: scale.range.from, to: scale.range.to });
    },
    getVisibleRange() {
      return null;
    },
    // Q-87: the zoom gesture converts pane-local pixels to logical slots.
    // 10 px per slot keeps the dragged-span assertion readable.
    coordinateToLogical(x) {
      return Number(x) / 10;
    },
    fitContent() {
      calls.fitContent += 1;
      if (scale.count > 0) {
        scale.range = { from: 0, to: scale.count - 1 };
      }
    },
    applyOptions() {},
    options() {
      return {};
    },
  };

  const fakeChart = {
    created: [],
    timeScale() {
      return timeScale;
    },
    addSeries(ctor, options) {
      const volume = !!(options && options.priceScaleId === "vol");
      const handle = series(volume ? "volume" : "price");
      this.created.push(handle);
      return handle;
    },
    addCandlestickSeries() {
      return series("price");
    },
    addLineSeries() {
      return series("price");
    },
    addAreaSeries() {
      return series("price");
    },
    addHistogramSeries() {
      return series("volume");
    },
    priceScale(id) {
      return id === "right" ? rightScale : { applyOptions() {} };
    },
    resize() {},
    fitContent() {
      calls.fitContent += 1;
      if (scale.count > 0) {
        scale.range = { from: 0, to: scale.count - 1 };
      }
    },
    applyOptions() {},
    options() {
      return {};
    },
  };

  // D3: the pointer capture surface. Real pointer capture is a browser API;
  // the stub records the calls so the suite can assert the capture is taken
  // at press and released through the one teardown funnel.
  const pointerCalls = [];
  const chartEl = {
    tagName: "DIV",
    clientWidth: PAGE_WIDTH,
    clientHeight: PAGE_HEIGHT,
    listeners: {},
    addEventListener(type, fn) {
      (this.listeners[type] = this.listeners[type] || []).push(fn);
    },
    fire(type, ev) {
      (this.listeners[type] || []).forEach((fn) => fn(ev || {}));
    },
    setPointerCapture(pointerId) {
      pointerCalls.push({ kind: "capture", pointerId });
    },
    releasePointerCapture(pointerId) {
      pointerCalls.push({ kind: "release", pointerId });
    },
    blur() {},
    appendChild() {},
    getBoundingClientRect() {
      return { width: PAGE_WIDTH, height: PAGE_HEIGHT, top: 0, left: 0 };
    },
  };
  const chevron = fakeButton();
  chevron.id = "goToLatest";
  const controls = {
    children: [],
    appendChild(child) {
      this.children.push(child);
      els[child.id] = child;
    },
  };
  // Q-86: register in chart.html's real body order — #chart first, then the
  // toolbar (the order that created the stacking hazard), then the chevron.
  els.chart = chartEl;
  els.controls = controls;
  els.goToLatest = chevron;

  const documentStub = {
    readyState: "complete",
    title: "",
    documentElement: {
      clientWidth: PAGE_WIDTH,
      clientHeight: PAGE_HEIGHT,
    },
    createElement(tag) {
      return fakeButton(tag);
    },
    getElementById(id) {
      return els[id] || null;
    },
    addEventListener() {},
  };

  const windowStub = {};
  globalThis.document = documentStub;
  globalThis.window = windowStub;
  globalThis.LightweightCharts = {
    createChart() {
      return fakeChart;
    },
    createSeriesMarkers() {
      return { setMarkers() {} };
    },
    CandlestickSeries: {},
    LineSeries: {},
    AreaSeries: {},
    HistogramSeries: {},
  };
  windowStub.LwEnvelope = require("./envelope.js");
  windowStub.LwInteraction = require("./interaction.js");
  // Q-87: chart.js forwards interaction ops to the gesture layer, which owns
  // the pan/zoom suppression the ZOOMING mode must engage. The module is a
  // shared require; reset its boot state so suites stay independent.
  windowStub.LwGestures = require("./gestures.js");
  windowStub.LwGestures.reset();
  const bridge = recordingBridge();
  windowStub.lwBridge = bridge;

  // A real reload: drop the glue from the require cache so its module state
  // (chart, series, follow flags) starts fresh against the new document.
  delete require.cache[require.resolve("./chart.js")];
  require("./chart.js"); // boots and publishes the window.lw* probe surface
  const page = windowStub;

  return {
    page, els, calls, scale, bridge, windowStub, documentStub,
    rightScale, fakeChart, pointerCalls,
  };
}

function seedBars(page, n, base = 100) {
  const ts = [];
  const open = [];
  const high = [];
  const low = [];
  const close = [];
  for (let i = 0; i < n; i++) {
    ts.push(1700000000 + i * 300);
    open.push(base + i * 0.1);
    high.push(base + i * 0.1 + 0.25);
    low.push(base + i * 0.1 - 0.25);
    close.push(base + i * 0.1 + 0.05);
  }
  const result = page.lwApplyOps({
    v: 1,
    ops: [{ op: "set_bars", series: "candles", cols: { ts, open, high, low, close } }],
  });
  assert.equal(result.error, null, "seed envelope applies");
}

const ids = (els) => els.controls.children.map((btn) => btn.id);

// Q-86: every press reports the handler's diagnostic state through the one
// existing bridge slot.
const controlReport = (control, value, range) => ({
  control,
  value,
  chart: true,
  range,
  error: null,
});

// ── (a) mount + no chart area lost (AC-D101.1, R186) ────────────────────────

test("(a) init mounts the four mirror controls once in order", () => {
  const { els } = boot();
  assert.deepEqual(ids(els), [
    "control-zoom-out",
    "control-zoom-in",
    "control-magnifier",
    "control-reset",
  ]);
  assert.equal(els["control-magnifier"].getAttribute("aria-pressed"), "false");
});

// Q-86 regression: the real page lists #chart before #controls, the order
// that made the library's positioned canvases able to swallow the click. The
// toolbar must stay above that layer and a real button click must narrow the
// range.
test("(a) the chart.html order still delivers a zoom-button click", () => {
  const order = [...HTML.matchAll(/<div id="(chart|controls)"/g)]
    .map((match) => match[1]);
  assert.deepEqual(order, ["chart", "controls"],
    "#chart still precedes #controls in the real page");

  const controlsRule = /#controls\s*\{([^}]*)\}/.exec(HTML);
  assert.ok(controlsRule, "#controls rule exists");
  const z = /z-index:\s*(\d+)/.exec(controlsRule[1]);
  assert.ok(z && Number(z[1]) >= 20,
    "#controls sits above the library's canvas stacking layer");
  assert.match(controlsRule[1], /pointer-events:\s*auto/,
    "#controls stays explicitly clickable");

  const { page, els, calls } = boot();
  assert.deepEqual(Object.keys(els).slice(0, 2), ["chart", "controls"],
    "the stub boots the same DOM order as chart.html");
  seedBars(page, 60);
  const before = page.lwVisibleRange().range;
  calls.range.length = 0;

  els["control-zoom-in"].click();

  assert.equal(calls.range.length, 1, "the click reached the real handler");
  assert.ok(calls.range[0].to - calls.range[0].from <
    before.to - before.from, "the click narrowed the visible range");
});

test("(a) #chart keeps the full viewport; the strip sits in the gutter", () => {
  const { els, documentStub } = boot();
  assert.equal(els.chart.clientWidth, documentStub.documentElement.clientWidth);
  assert.equal(els.chart.clientWidth, PAGE_WIDTH);
  assert.equal(els.chart.clientHeight, PAGE_HEIGHT);

  const chartRule = /#chart\s*\{([^}]*)\}/.exec(HTML);
  assert.ok(chartRule, "#chart rule exists");
  assert.match(chartRule[1], /width:\s*100%/);
  assert.match(chartRule[1], /height:\s*100%/);

  const controlsRule = /#controls\s*\{([^}]*)\}/.exec(HTML);
  assert.ok(controlsRule, "#controls rule exists");
  const right = /right:\s*(\d+)px/.exec(controlsRule[1]);
  assert.ok(right, "#controls is anchored to the right gutter");
  assert.ok(Number(right[1]) >= PRICE_SCALE_ALLOWANCE_PX,
    "the strip stays inside the reserved price-scale gutter");
});

// ── (b) a zoom click: one viewport change, one report (S-P30-1) ─────────────

test("(b) zoom-in narrows the range once by 0.8 and reports once", () => {
  const { page, els, calls, bridge } = boot();
  seedBars(page, 60);
  const before = page.lwVisibleRange().range;
  assert.ok(before);
  calls.range.length = 0;
  bridge.calls.controlPressed.length = 0;

  els["control-zoom-in"].click();

  const mid = (before.from + before.to) / 2;
  const half = ((before.to - before.from) / 2) * 0.8;
  assert.equal(calls.range.length, 1, "exactly one range change in the turn");
  assert.ok(Math.abs(calls.range[0].from - (mid - half)) < 1e-9);
  assert.ok(Math.abs(calls.range[0].to - (mid + half)) < 1e-9);
  assert.deepEqual(bridge.calls.controlPressed, [
    controlReport("zoom-in", null, { from: before.from, to: before.to }),
  ]);
});

// ── (c) Reset re-frames a panned series (S-P30-1) ───────────────────────────

test("(c) reset re-frames the series and following returns", () => {
  const { page, els, calls, bridge } = boot();
  seedBars(page, 60);
  for (let i = 0; i < 6; i++) {
    els.chart.fire("keydown", { key: "ArrowLeft", preventDefault() {} });
  }
  assert.equal(page.lwIsFollowing(), false, "the pan moved the viewport away");
  const fitsBefore = calls.fitContent;
  const panned = page.lwVisibleRange().range;

  els["control-reset"].click();

  assert.ok(calls.fitContent > fitsBefore, "Reset re-frames through fitToWidth");
  assert.equal(page.lwIsFollowing(), true);
  assert.deepEqual(bridge.calls.controlPressed.slice(-1), [
    controlReport("reset", null, { from: panned.from, to: panned.to }),
  ]);
});

// ── (d)/(e) the durable mode drives the latch ────────────────────────────────

test("(d) interaction mode ops drive aria-pressed; a zoom op changes nothing", () => {
  const { page, els } = boot();
  const btn = els["control-magnifier"];

  let result = page.lwApplyChannel("interaction", {
    v: 1,
    ops: [{ op: "router_mode", mode: "ZOOMING" }],
  });
  assert.equal(result.error, null);
  assert.equal(btn.getAttribute("aria-pressed"), "true");

  result = page.lwApplyChannel("interaction", {
    v: 1,
    ops: [{ op: "reset_view", mode: "IDLE" }],
  });
  assert.equal(result.error, null);
  assert.equal(btn.getAttribute("aria-pressed"), "false");

  result = page.lwApplyChannel("interaction", {
    v: 1,
    ops: [{ op: "zoom", step: 1 }],
  });
  assert.equal(result.error, null);
  assert.equal(btn.getAttribute("aria-pressed"), "false", "a zoom op is not state");
});

test("(e) a refused mode op never leaves the magnifier pressed", () => {
  const { page, els } = boot();
  const btn = els["control-magnifier"];

  page.lwApplyChannel("interaction", {
    v: 1,
    ops: [{ op: "router_mode", mode: "ZOOMING" }],
  });
  assert.equal(btn.getAttribute("aria-pressed"), "true");

  page.lwApplyChannel("interaction", {
    v: 1,
    ops: [{ op: "router_mode", mode: "ALARM_PLACING", refused: true }],
  });
  assert.equal(btn.getAttribute("aria-pressed"), "false",
    "the refused state is never advertised");

  // AR-P30-2: replaying the mode op is idempotent.
  page.lwApplyChannel("interaction", {
    v: 1,
    ops: [{ op: "router_mode", mode: "ALARM_PLACING", refused: true }],
  });
  assert.equal(btn.getAttribute("aria-pressed"), "false");
});

// ── (f) a second load mounts once; a second call appends nothing ────────────

test("(f) a fresh document mounts four; a second mount adds none", () => {
  const first = boot();
  assert.equal(first.els.controls.children.length, 4);

  const second = boot();
  assert.equal(second.els.controls.children.length, 4);

  const again = second.windowStub.LwInteraction.mountControls(
    second.els.controls,
    () => null,
  );
  assert.equal(again.length, 4);
  assert.equal(second.els.controls.children.length, 4);
});

// ── (g) FI-P30-1: a no-range press is a viewport no-op, never a refusal ────

test("(g) zoom-in with no visible range does nothing and reports once", () => {
  const { page, els, calls, bridge, scale } = boot();
  assert.equal(scale.range, null);
  calls.range.length = 0;
  bridge.calls.controlPressed.length = 0;
  bridge.calls.zoomRefused.length = 0;

  els["control-zoom-in"].click();

  assert.equal(scale.range, null, "no viewport change");
  assert.equal(calls.range.length, 0, "zoom() was not called");
  assert.equal(bridge.calls.zoomRefused.length, 0, "no fabricated refusal");
  assert.deepEqual(bridge.calls.controlPressed, [
    controlReport("zoom-in", null, null),
  ]);
});

// ── (h) Q-86: the right price axis follows a symbol change ──────────────────

test("(h) a new-symbol replace re-arms the right price scale onto the new prices", () => {
  const { page, rightScale } = boot();
  seedBars(page, 40, 100);
  assert.ok(rightScale.range);
  assert.ok(rightScale.range.min <= 99.75 && rightScale.range.max >= 104,
    "the first symbol is priced on the right scale");

  // The reported defect: the old ticker's range is stuck (a user price zoom
  // leaves autoscale off), and the replacement lands with that range.
  rightScale.autoScale = false;
  rightScale.range = { min: 99, max: 106 };
  rightScale.calls.length = 0;

  // Q-93: the new-symbol signal is the explicit intent, not the missing
  // `same_symbol` directive — drive it before the replace, as production does.
  const intent = page.lwApplyChannel("interaction", {
    v: 1,
    ops: [{
      op: "router_mode", mode: "IDLE", intent: "symbol_change", refused: false,
    }],
  });
  assert.equal(intent.error, null);

  seedBars(page, 40, 7000); // symbol B, no same_symbol continuity directive

  const rows = page.lwSnapshot().candles;
  const low = Math.min(...rows.map((row) => row.low));
  const high = Math.max(...rows.map((row) => row.high));
  assert.ok(rightScale.calls.some((options) => options &&
    options.autoScale === true),
    "the replace re-armed price autoscale");
  assert.equal(rightScale.autoScale, true);
  assert.ok(rightScale.range, "the new symbol has a price range");
  assert.ok(rightScale.range.min <= low && rightScale.range.max >= high,
    "the page's price range covers symbol B, not the previous ticker");
});

test("(h) the symbol_change intent re-arms autoscale; a live tick never does", () => {
  const { page, rightScale } = boot();
  seedBars(page, 20, 100);
  rightScale.autoScale = false;
  rightScale.range = { min: 99, max: 102 };
  rightScale.calls.length = 0;

  const result = page.lwApplyChannel("interaction", {
    v: 1,
    ops: [{
      op: "router_mode", mode: "IDLE", intent: "symbol_change", refused: false,
    }],
  });
  assert.equal(result.error, null);
  assert.ok(rightScale.calls.some((options) => options &&
    options.autoScale === true), "the intent re-armed autoscale");

  rightScale.calls.length = 0;
  const last = page.lwSnapshot().candles.slice(-1)[0];
  const tickTime = last.time + 300;
  const tick = page.lwApplyOps({
    v: 1,
    ops: [{
      op: "update_bar", series: "candles",
      cols: {
        ts: [tickTime], open: [100], high: [100.25], low: [99.75], close: [100.05],
      },
    }],
  });
  assert.equal(tick.error, null);
  assert.equal(rightScale.calls.length, 0,
    "a tick must not touch (or fight) the user's price scale");
});

// ── (i) Q-87/Q-88: ZOOMING is a real rectangle drag-to-zoom mode ───────────

test("(i) a drag in ZOOMING narrows both axes and keeps the mode on", () => {
  const { page, els, calls } = boot();
  seedBars(page, 60);
  page.lwApplyChannel("interaction", {
    v: 1,
    ops: [{ op: "router_mode", mode: "ZOOMING" }],
  });
  assert.equal(page.lwRouterState().mode, "ZOOMING");
  calls.range.length = 0;

  // 10 px per logical slot (the stub's coordinateToLogical): 100..200 px is
  // slots 10..20. The y drag 100..200 pins prices 104..103.
  els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
  els.chart.fire("pointermove", { clientX: 200, clientY: 200 });

  const band = page.lwZoomProbe().band;
  assert.ok(band, "the drag draws a selection rectangle");
  assert.equal(band.width, "100px", "the band spans the dragged x range");
  assert.equal(band.height, "100px", "the band spans the dragged y range");

  els.chart.fire("pointerup", { clientX: 200, clientY: 200 });

  assert.equal(calls.range.length, 1, "one viewport change per drag");
  assert.deepEqual(calls.range[0], { from: 10, to: 20 },
    "the time range lands on the dragged span");

  const provider = page.lwHandles().candles._autoscaleProvider;
  assert.equal(typeof provider, "function", "the price axis is pinned");
  assert.deepEqual(provider().priceRange, { minValue: 103, maxValue: 104 },
    "the price range comes from the band's two y values");

  const rows = page.lwSnapshot().candles;
  const low = Math.min(...rows.map((row) => row.low));
  const high = Math.max(...rows.map((row) => row.high));
  const pinned = provider().priceRange;
  assert.ok(pinned.minValue >= low && pinned.maxValue <= high,
    "the pinned band sits inside the loaded prices");
  assert.ok(pinned.maxValue - pinned.minValue < high - low,
    "the pin narrows the default autoscaled price range");

  assert.equal(page.lwZoomProbe().band, null, "the band clears on release");
  assert.equal(page.lwRouterState().mode, "ZOOMING",
    "the mode stays on after a zoom (repeatable)");
});

test("(i) pan/zoom is suppressed in ZOOMING and restored after the router exits", () => {
  const { page } = boot();
  page.lwApplyChannel("interaction", {
    v: 1,
    ops: [{ op: "router_mode", mode: "ZOOMING" }],
  });
  assert.equal(page.lwGestureState().panZoomSuppressed, true,
    "ZOOMING owns the pointer: the library's pan/zoom is off");

  page.lwApplyChannel("interaction", {
    v: 1,
    ops: [{ op: "reset_view", mode: "IDLE" }],
  });
  assert.equal(page.lwGestureState().panZoomSuppressed, false,
    "leaving ZOOMING restores the library's pan/zoom");
});

test("(i) Esc mid-drag cancels only the drag: band gone, mode kept, view intact", () => {
  const { page, els, bridge, calls } = boot();
  seedBars(page, 60);
  page.lwApplyChannel("interaction", {
    v: 1,
    ops: [{ op: "router_mode", mode: "ZOOMING" }],
  });
  bridge.calls.controlPressed.length = 0;
  calls.range.length = 0;
  const before = page.lwVisibleRange().range;

  els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
  els.chart.fire("pointermove", { clientX: 200, clientY: 200 });
  assert.ok(page.lwZoomProbe().band, "the band is live mid-drag");

  els.chart.fire("keydown", { key: "Escape", preventDefault() {} });

  assert.equal(page.lwZoomProbe().band, null, "the band is removed");
  assert.equal(page.lwZoomProbe().selection, null, "the drag is cancelled");
  assert.equal(page.lwRouterState().mode, "ZOOMING",
    "the mode stays active — leaving is the button's job");
  assert.deepEqual(page.lwVisibleRange().range, before,
    "the view is unchanged");
  assert.equal(calls.range.length, 0, "no range was applied");
  assert.equal(bridge.calls.controlPressed.length, 0,
    "no off intent is reported");

  // A release after the cancel is inert.
  els.chart.fire("pointerup", { clientX: 200, clientY: 200 });
  assert.equal(calls.range.length, 0, "the cancelled drag never zooms");
  assert.equal(page.lwHandles().candles._autoscaleProvider(), null,
    "the cancelled drag never pins the price scale");
});

test("(i) right-click mid-drag cancels the drag and nothing else", () => {
  const { page, els, calls } = boot();
  seedBars(page, 60);
  page.lwApplyChannel("interaction", {
    v: 1,
    ops: [{ op: "router_mode", mode: "ZOOMING" }],
  });
  calls.range.length = 0;

  els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
  els.chart.fire("pointermove", { clientX: 200, clientY: 200 });
  assert.ok(page.lwZoomProbe().band);

  els.chart.fire("pointerdown", {
    clientX: 200, clientY: 200, button: 2,
  });

  assert.equal(page.lwZoomProbe().band, null, "the band is removed");
  assert.equal(page.lwRouterState().mode, "ZOOMING", "the mode stays active");
  assert.equal(calls.range.length, 0, "the view is unchanged");
});

test("(i) a magnifier click waits for the router_mode op before latching", () => {
  const { page, els, bridge } = boot();
  const btn = els["control-magnifier"];
  bridge.calls.controlPressed.length = 0;

  btn.click();

  assert.equal(btn.getAttribute("aria-pressed"), "false",
    "no optimistic latch: the production click has no synchronous answer");
  assert.deepEqual(
    bridge.calls.controlPressed.map((r) => [r.control, r.value]),
    [["magnifier", true]],
    "the click still reports the requested state");

  page.lwApplyChannel("interaction", {
    v: 1,
    ops: [{ op: "router_mode", mode: "ZOOMING" }],
  });
  assert.equal(btn.getAttribute("aria-pressed"), "true",
    "the authoritative router_mode op sets the latch");
});

// ── (j) Q-88: the magnifier's full selection contract ─────────────────────

function enterZoom(page) {
  page.lwApplyChannel("interaction", {
    v: 1,
    ops: [{ op: "router_mode", mode: "ZOOMING" }],
  });
  assert.equal(page.lwRouterState().mode, "ZOOMING");
}

test("(j) a near-zero-area drag leaves both axes untouched", () => {
  const { page, els, calls } = boot();
  seedBars(page, 60);
  enterZoom(page);
  calls.range.length = 0;
  const before = page.lwVisibleRange().range;

  // 3 bars wide (< Z_MIN_SPAN_BARS = 5), full height.
  els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
  els.chart.fire("pointermove", { clientX: 130, clientY: 200 });
  els.chart.fire("pointerup", { clientX: 130, clientY: 200 });

  // 1 price row tall (< Z_MIN_PRICE_ROWS = 2), wide enough in time.
  els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
  els.chart.fire("pointermove", { clientX: 200, clientY: 101 });
  els.chart.fire("pointerup", { clientX: 200, clientY: 101 });

  assert.equal(calls.range.length, 0, "no time zoom was applied");
  assert.deepEqual(page.lwVisibleRange().range, before,
    "the logical range is untouched");
  const provider = page.lwHandles().candles._autoscaleProvider;
  assert.equal(typeof provider, "function",
    "the boot provider stays installed (never swapped for null)");
  assert.equal(provider(), null,
    "unpinned autoscale falls back to the library's normal range");
});

test("(j) a drag starting outside the plot does nothing", () => {
  const { page, els, calls } = boot();
  seedBars(page, 60);
  enterZoom(page);
  calls.range.length = 0;
  const before = page.lwVisibleRange().range;

  els.chart.fire("pointerdown", { clientX: -20, clientY: 150 });
  assert.equal(page.lwZoomProbe().selection, null,
    "a press outside the container starts no selection");
  els.chart.fire("pointermove", { clientX: 200, clientY: 200 });
  els.chart.fire("pointerup", { clientX: 200, clientY: 200 });

  assert.equal(calls.range.length, 0, "no time zoom was applied");
  assert.deepEqual(page.lwVisibleRange().range, before);
  const provider = page.lwHandles().candles._autoscaleProvider;
  assert.equal(typeof provider, "function",
    "the boot provider stays installed (never swapped for null)");
  assert.equal(provider(), null,
    "no pin: the provider falls back to normal autoscale");
});

test("(j) Reset restores the saved margins after a second pin", () => {
  const { page, els, rightScale } = boot();
  seedBars(page, 60);
  enterZoom(page);

  els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
  els.chart.fire("pointermove", { clientX: 200, clientY: 200 });
  els.chart.fire("pointerup", { clientX: 200, clientY: 200 });
  assert.equal(typeof page.lwHandles().candles._autoscaleProvider, "function",
    "the drag pinned the price axis");
  // S-P33-13: the pin keeps autoscale armed and zeroes the pane margins.
  assert.equal(rightScale.autoScale, true, "the pin keeps autoscale armed");
  assert.deepEqual(rightScale.scaleMargins, { top: 0, bottom: 0 },
    "the pane margins are zeroed while pinned");
  assert.ok(rightScale.calls.some((options) => options &&
    options.autoScale === true &&
    options.scaleMargins && options.scaleMargins.top === 0 &&
    options.scaleMargins.bottom === 0),
  "the release applies autoscale + zeroed margins");

  // A second pin without a clear must not overwrite the saved pair: the live
  // margins are already {0, 0}, so saving them again would lose 0.2/0.1.
  els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
  els.chart.fire("pointermove", { clientX: 200, clientY: 200 });
  els.chart.fire("pointerup", { clientX: 200, clientY: 200 });
  assert.deepEqual(rightScale.scaleMargins, { top: 0, bottom: 0 },
    "a second pin leaves the margins zeroed");

  rightScale.calls.length = 0;
  els["control-reset"].click();

  const provider = page.lwHandles().candles._autoscaleProvider;
  assert.equal(typeof provider, "function",
    "Reset keeps the one provider installed (never assigns null)");
  assert.equal(provider(), null,
    "the provider now returns null — normal autoscale");
  assert.ok(rightScale.calls.some((options) => options &&
    options.autoScale === true), "Reset re-arms price autoscale");
  assert.ok(rightScale.calls.some((options) => options &&
    options.scaleMargins && options.scaleMargins.top === 0.2 &&
    options.scaleMargins.bottom === 0.1),
  "Reset restores the pair saved on the first pin");
  assert.equal(rightScale.autoScale, true);
  assert.deepEqual(rightScale.scaleMargins, { top: 0.2, bottom: 0.1 },
    "the saved pair survived the second pin");
});

// Q-89 regression: the library CALLS whatever `autoscaleInfoProvider` holds on
// every autoscale pass. The old Reset path assigned null, so that call threw
// "this.yn.autoscaleInfoProvider is not a function". The option must stay a
// function on every price series, and the call itself must return a range
// while pinned and null (normal autoscale) once cleared.
test("(j) every price series keeps a callable provider through pin and Reset", () => {
  const { page, els, fakeChart } = boot();
  seedBars(page, 60);
  const priceSeries = () => fakeChart.created.filter((s) => s._kind === "price");

  assert.equal(priceSeries().length, 3,
    "candles, line and area are the three price series");
  for (const handle of priceSeries()) {
    assert.equal(typeof handle._autoscaleProvider, "function",
      "the provider is installed on every price series at boot");
    assert.equal(handle._autoscaleProvider(), null,
      "unpinned autoscale falls back to the library's normal range");
  }

  enterZoom(page);
  els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
  els.chart.fire("pointermove", { clientX: 200, clientY: 200 });
  els.chart.fire("pointerup", { clientX: 200, clientY: 200 });

  // Simulate the library's autoscale pass: CALL the recorded provider.
  for (const handle of priceSeries()) {
    assert.equal(typeof handle._autoscaleProvider, "function",
      "a pin never swaps the option for a non-function");
    assert.deepEqual(handle._autoscaleProvider().priceRange,
      { minValue: 103, maxValue: 104 },
      "the autoscale pass receives the pinned band");
  }

  els["control-reset"].click();

  for (const handle of priceSeries()) {
    assert.equal(typeof handle._autoscaleProvider, "function",
      "Reset never assigns null to the option");
    assert.equal(handle._autoscaleProvider(), null,
      "Reset returns every price series to normal autoscale");
  }
});

// Q-97 regression (the Q-88 defect): the library calls
// `autoscaleInfoProvider` with its own `baseImplementation` and reads a
// `null` return as "this series has no autoscale info" — it does NOT mean
// "use the default". Returning null unpinned therefore excluded every price
// series from autoscaling (the right axis parked on the empty-series default
// while the bars rendered, and coordinateToPrice fell outside the series).
// The installed provider must forward to the library's base when unpinned and
// shadow it only while a magnifier pin is set.
test("(j) the provider forwards to the library's base implementation when unpinned", () => {
  const { page, els, fakeChart } = boot();
  seedBars(page, 60);
  const priceSeries = () =>
    fakeChart.created.filter((s) => s._kind === "price");
  const sentinel = { priceRange: { min: 1, max: 2 } };
  const base = () => sentinel;

  assert.equal(priceSeries().length, 3,
    "candles, line and area are the three price series");
  for (const handle of priceSeries()) {
    assert.equal(typeof handle._autoscaleProvider, "function",
      "the provider is a function on every price series");
    assert.deepEqual(handle._autoscaleProvider(base), sentinel,
      "unpinned: the provider forwards to the library's base implementation");
  }

  enterZoom(page);
  els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
  els.chart.fire("pointermove", { clientX: 200, clientY: 200 });
  els.chart.fire("pointerup", { clientX: 200, clientY: 200 });

  // Simulate the library's autoscale pass: CALL the recorded provider with
  // the base implementation it would pass.
  for (const handle of priceSeries()) {
    assert.equal(typeof handle._autoscaleProvider, "function",
      "a pin never swaps the option for a non-function");
    const answer = handle._autoscaleProvider(base);
    assert.deepEqual(answer.priceRange, { minValue: 103, maxValue: 104 },
      "pinned: the pin shadows the library's base implementation");
    assert.notDeepEqual(answer, sentinel,
      "pinned: the sentinel is never returned");
  }

  els["control-reset"].click();

  for (const handle of priceSeries()) {
    assert.equal(typeof handle._autoscaleProvider, "function",
      "Reset never assigns null to the option");
    assert.deepEqual(handle._autoscaleProvider(base), sentinel,
      "after Reset: the provider forwards to the library's base again");
  }
});

test("(j) the cluster is disabled with no bars and enabled after a load", () => {
  const { page, els } = boot();
  const cluster = [
    "control-zoom-out",
    "control-zoom-in",
    "control-magnifier",
    "control-reset",
  ];

  for (const id of cluster) {
    assert.equal(els[id].disabled, true, id + " is disabled with no bars");
  }

  seedBars(page, 10);
  for (const id of cluster) {
    assert.equal(els[id].disabled, false, id + " is enabled once bars load");
  }

  page.lwApplyOps({
    v: 1,
    ops: [{ op: "clear", series: "candles" }],
  });
  for (const id of cluster) {
    assert.equal(els[id].disabled, true, id + " disables again on a clear");
  }
});

// ── Q-90 adversarial battery ──────────────────────────────────────────────
//
// These cases audit the page after the Q-86..Q-89 control / magnifier /
// price-pin work. They drive the real chart.js and gestures.js; every fix the
// battery exposes ships with its regression here.

// (A) Envelope isolation: a throwing op must be reported and skipped, while
// the remaining ops in the same envelope still land. This is the Q-88 shape:
// the candle `setData` threw inside autoscale and every later op died,
// leaving an empty price pane over a rendered volume pane.
test("(A) a throwing op is isolated and later ops in the envelope land", () => {
  const { page, calls } = boot();
  const candles = page.lwHandles().candles;
  candles.setData = () => {
    throw new Error("candle setData boom");
  };
  calls.range.length = 0;

  const ts = [1700000000, 1700000300];
  const result = page.lwApplyOps({
    v: 1,
    ops: [
      {
        op: "set_bars", series: "candles",
        cols: {
          ts,
          open: [100, 101],
          high: [101, 102],
          low: [99, 100],
          close: [100.5, 101.5],
        },
      },
      {
        op: "set_volume", series: "volume",
        cols: { ts, value: [10, 20] },
      },
    ],
  });

  assert.match(result.error, /set_bars/,
    "the failing op is named in the envelope result");
  assert.match(result.error, /candle setData boom/,
    "the exception is reported, not swallowed");
  assert.equal(page.lwSnapshot().volume.length, 2,
    "the volume op later in the same envelope still applied");
  assert.equal(page.lwHandles().volume._rows.length, 2,
    "the volume series really received its rows");
});

// (B) Provider robustness: the installed provider stays a function on every
// price series and a junk live pin (`null`, `{}`, NaN range) is "no pin",
// never a malformed range the library would consume.
test("(B) the installed provider is callable and copes with junk pins", () => {
  const { page, fakeChart } = boot();
  const priceSeries = () => fakeChart.created.filter((s) => s._kind === "price");
  assert.equal(priceSeries().length, 3);
  for (const handle of priceSeries()) {
    assert.equal(typeof handle._autoscaleProvider, "function",
      "every price series carries a callable provider");
  }

  const probe = page.lwPricePinProbe;
  assert.equal(probe(null).range, null, "null pin is normal autoscale");
  assert.equal(probe({}).range, null, "{} pin is normal autoscale");
  assert.equal(probe({ min: NaN, max: NaN }).range, null,
    "a NaN pin is normal autoscale");

  const pinned = probe({ min: 103, max: 104 });
  assert.deepEqual(pinned.range, { priceRange: { minValue: 103, maxValue: 104 } });
  for (const handle of priceSeries()) {
    assert.deepEqual(handle._autoscaleProvider(),
      { priceRange: { minValue: 103, maxValue: 104 } },
      "the installed provider reads the valid pin");
  }

  probe(null);
  for (const handle of priceSeries()) {
    assert.equal(handle._autoscaleProvider(), null,
      "clearing the pin returns the provider to normal autoscale");
  }
});

// (C) Magnifier: a right-to-left / bottom-to-top drag is the same valid
// rectangle as the left-to-right / top-to-bottom one.
test("(C) a reversed drag is a valid rectangle", () => {
  const { page, els, calls, rightScale } = boot();
  seedBars(page, 60);
  enterZoom(page);
  calls.range.length = 0;

  els.chart.fire("pointerdown", { clientX: 200, clientY: 200 });
  els.chart.fire("pointermove", { clientX: 100, clientY: 100 });
  els.chart.fire("pointerup", { clientX: 100, clientY: 100 });

  assert.deepEqual(calls.range, [{ from: 10, to: 20 }],
    "the time span is sorted and applied once");
  assert.deepEqual(page.lwHandles().candles._autoscaleProvider().priceRange,
    { minValue: 103, maxValue: 104 }, "the price span is sorted too");
  assert.equal(rightScale.autoScale, true,
    "the pin keeps autoscale armed (P33/D124)");
  assert.deepEqual(rightScale.scaleMargins, { top: 0, bottom: 0 },
    "the pane margins are zeroed while pinned");
});

// (C) A second pointerup after a valid release is inert.
test("(C) a double pointerup applies the zoom exactly once", () => {
  const { page, els, calls } = boot();
  seedBars(page, 60);
  enterZoom(page);
  calls.range.length = 0;

  els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
  els.chart.fire("pointermove", { clientX: 200, clientY: 200 });
  els.chart.fire("pointerup", { clientX: 200, clientY: 200 });
  els.chart.fire("pointerup", { clientX: 200, clientY: 200 });

  assert.equal(calls.range.length, 1, "only the first release zooms");
});

// (C) pointercancel mid-drag abandons the selection: no zoom, no pin.
test("(C) pointercancel mid-drag cancels without touching the view", () => {
  const { page, els, calls } = boot();
  seedBars(page, 60);
  enterZoom(page);
  calls.range.length = 0;
  const before = page.lwVisibleRange().range;

  els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
  els.chart.fire("pointermove", { clientX: 200, clientY: 200 });
  assert.ok(page.lwZoomProbe().selection, "the drag is live");

  els.chart.fire("pointercancel", {});

  assert.equal(page.lwZoomProbe().selection, null, "the selection is dropped");
  assert.equal(page.lwZoomProbe().band, null, "the band is removed");
  els.chart.fire("pointerup", { clientX: 200, clientY: 200 });
  assert.equal(calls.range.length, 0, "a cancelled drag never zooms");
  assert.deepEqual(page.lwVisibleRange().range, before, "the view is intact");
  assert.equal(page.lwHandles().candles._autoscaleProvider(), null,
    "a cancelled drag never pins the price scale");
});

// (C) Reset mid-drag invalidates the in-flight selection. Before the fix the
// release after Reset re-applied the stale rectangle and re-pinned the scale.
test("(C) Reset mid-drag cancels the selection and the release is inert", () => {
  const { page, els, calls, rightScale } = boot();
  seedBars(page, 60);
  enterZoom(page);
  calls.range.length = 0;

  els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
  els.chart.fire("pointermove", { clientX: 200, clientY: 200 });
  assert.ok(page.lwZoomProbe().selection, "the drag is live");

  els["control-reset"].click();

  assert.equal(page.lwZoomProbe().selection, null,
    "Reset drops the in-flight selection");
  assert.equal(page.lwZoomProbe().band, null, "Reset removes the band");
  assert.equal(page.lwHandles().candles._autoscaleProvider(), null,
    "Reset leaves the price scale unpinned");
  assert.equal(rightScale.autoScale, true, "Reset re-armed autoscale");

  els.chart.fire("pointerup", { clientX: 200, clientY: 200 });
  assert.equal(calls.range.length, 0,
    "the release after Reset never re-zooms the reset view");
  assert.equal(page.lwHandles().candles._autoscaleProvider(), null,
    "the release after Reset never re-pins the price scale");
});

// (C) A drag while no bars are loaded is inert: nothing to zoom, nothing to
// pin. (The channel can still enter ZOOMING; the gesture must refuse.)
test("(C) a drag with no bars changes nothing", () => {
  const { page, els, calls, rightScale } = boot();
  enterZoom(page);
  calls.range.length = 0;

  assert.doesNotThrow(() => {
    els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
    els.chart.fire("pointermove", { clientX: 200, clientY: 200 });
    els.chart.fire("pointerup", { clientX: 200, clientY: 200 });
  });

  assert.equal(calls.range.length, 0, "no time zoom without bars");
  assert.equal(page.lwHandles().candles._autoscaleProvider(), null,
    "no price pin without bars");
  assert.equal(rightScale.autoScale, true, "autoscale stays armed");
});

// (C) A symbol change while ZOOMING drops the pin and any in-flight drag.
test("(C) a symbol change while ZOOMING clears the pin and selection", () => {
  const { page, els, rightScale } = boot();
  seedBars(page, 60);
  enterZoom(page);

  els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
  els.chart.fire("pointermove", { clientX: 200, clientY: 200 });
  els.chart.fire("pointerup", { clientX: 200, clientY: 200 });
  assert.deepEqual(page.lwHandles().candles._autoscaleProvider().priceRange,
    { minValue: 103, maxValue: 104 }, "the first zoom pinned the scale");
  assert.equal(rightScale.autoScale, true,
    "the pin keeps autoscale armed");
  assert.deepEqual(rightScale.scaleMargins, { top: 0, bottom: 0 });

  // A second drag is in flight when the symbol change lands.
  els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
  els.chart.fire("pointermove", { clientX: 200, clientY: 200 });
  assert.ok(page.lwZoomProbe().selection, "the drag is live");

  const result = page.lwApplyChannel("interaction", {
    v: 1,
    ops: [{
      op: "router_mode", mode: "ZOOMING", intent: "symbol_change",
    }],
  });
  assert.equal(result.error, null);
  assert.equal(page.lwZoomProbe().selection, null,
    "the symbol change drops the in-flight drag");
  assert.equal(page.lwHandles().candles._autoscaleProvider(), null,
    "the previous ticker's pin is gone");
  assert.equal(rightScale.autoScale, true, "autoscale is re-armed");

  els.chart.fire("pointerup", { clientX: 200, clientY: 200 });
  assert.equal(page.lwHandles().candles._autoscaleProvider(), null,
    "the release after the symbol change never re-pins");
});

// (C) The same guarantee on the data path: a new-symbol full replace landing
// while a magnifier drag is live drops the selection and the old ticker's pin.
test("(C) a new-symbol replace mid-drag drops the selection and pin", () => {
  const { page, els, calls } = boot();
  seedBars(page, 60);
  enterZoom(page);

  els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
  els.chart.fire("pointermove", { clientX: 200, clientY: 200 });
  els.chart.fire("pointerup", { clientX: 200, clientY: 200 });
  assert.ok(page.lwHandles().candles._autoscaleProvider(),
    "the first zoom pinned the scale");

  els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
  els.chart.fire("pointermove", { clientX: 200, clientY: 200 });
  assert.ok(page.lwZoomProbe().selection, "the drag is live");

  calls.range.length = 0;
  // Q-93: arm the explicit symbol-change intent before the replace — a
  // no-directive replace alone is not a symbol change.
  const intent = page.lwApplyChannel("interaction", {
    v: 1,
    ops: [{
      op: "router_mode", mode: "ZOOMING", intent: "symbol_change",
    }],
  });
  assert.equal(intent.error, null);
  seedBars(page, 30, 7000); // symbol B, no same_symbol continuity

  assert.equal(page.lwZoomProbe().selection, null,
    "the new-symbol replace drops the in-flight drag");
  assert.equal(page.lwHandles().candles._autoscaleProvider(), null,
    "the new-symbol replace drops the previous pin");
  els.chart.fire("pointerup", { clientX: 200, clientY: 200 });
  assert.equal(page.lwHandles().candles._autoscaleProvider(), null,
    "the release after the replace never re-pins");
});

// (D) The whole price-scale sequence: load autoscales and covers the data,
// the magnifier pins with autoscale armed and zeroed margins, Reset restores
// the saved margins, a symbol change restores them again.
test("(D) the price-scale sequence through load, zoom, Reset and symbol change", () => {
  const { page, els, rightScale } = boot();
  seedBars(page, 60);
  const rows = page.lwSnapshot().candles;
  const low = Math.min(...rows.map((row) => row.low));
  const high = Math.max(...rows.map((row) => row.high));

  assert.equal(rightScale.autoScale, true, "a plain load autoscales");
  assert.ok(rightScale.range &&
    rightScale.range.min <= low && rightScale.range.max >= high,
    "the plain-load range covers the loaded data");

  enterZoom(page);
  els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
  els.chart.fire("pointermove", { clientX: 200, clientY: 200 });
  els.chart.fire("pointerup", { clientX: 200, clientY: 200 });
  assert.equal(rightScale.autoScale, true,
    "a magnifier zoom keeps autoscale armed");
  assert.deepEqual(rightScale.scaleMargins, { top: 0, bottom: 0 },
    "the magnifier zeroes the pane margins");
  assert.deepEqual(page.lwHandles().candles._autoscaleProvider().priceRange,
    { minValue: 103, maxValue: 104 });

  els["control-reset"].click();
  assert.equal(rightScale.autoScale, true, "Reset re-arms autoscale");
  assert.deepEqual(rightScale.scaleMargins, { top: 0.2, bottom: 0.1 },
    "Reset restores the saved margins");
  assert.equal(page.lwHandles().candles._autoscaleProvider(), null,
    "Reset drops the pin");
  assert.ok(rightScale.range &&
    rightScale.range.min <= low && rightScale.range.max >= high,
    "the re-armed range covers the data again");

  // Pin once more, then change symbol while still in ZOOMING.
  els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
  els.chart.fire("pointermove", { clientX: 200, clientY: 200 });
  els.chart.fire("pointerup", { clientX: 200, clientY: 200 });
  assert.equal(rightScale.autoScale, true,
    "the second zoom pins again with autoscale armed");
  assert.deepEqual(rightScale.scaleMargins, { top: 0, bottom: 0 },
    "the second zoom zeroes the margins again");

  page.lwApplyChannel("interaction", {
    v: 1,
    ops: [{
      op: "router_mode", mode: "ZOOMING", intent: "symbol_change",
    }],
  });
  assert.equal(rightScale.autoScale, true, "a symbol change re-arms autoscale");
  assert.equal(page.lwHandles().candles._autoscaleProvider(), null,
    "a symbol change drops the previous pin");
  assert.ok(rightScale.range &&
    rightScale.range.min <= low && rightScale.range.max >= high,
    "the re-armed range still covers the data");
});

// (E) Controls: a press before the page is ready (no bridge) and the disabled
// cluster with no bars are inert — they never throw and never move the view.
test("(E) presses with no bridge / no bars are inert and never throw", () => {
  const { page, els, calls, scale, windowStub } = boot();
  delete windowStub.lwBridge; // page not ready / offscreen bridge absent
  const cluster = [
    "control-zoom-out",
    "control-zoom-in",
    "control-magnifier",
    "control-reset",
  ];

  assert.equal(scale.range, null);
  for (const id of cluster) {
    assert.equal(els[id].disabled, true, id + " is disabled with no bars");
  }
  calls.range.length = 0;

  assert.doesNotThrow(() => {
    for (const id of cluster) els[id].click();
  }, "no press may throw without a bridge");

  assert.equal(calls.range.length, 0, "no press moved the viewport");
  assert.equal(scale.range, null, "the viewport is still unset");
  assert.equal(page.lwZoomProbe().selection, null);
});

// (F) Replay: the interaction log is durable state, not a step list. Replaying
// it must never re-apply a zoom step (no setVisibleLogicalRange).
test("(F) replaying the interaction log never re-applies a zoom step", () => {
  const { page, calls } = boot();
  seedBars(page, 60);
  calls.range.length = 0;

  const log = {
    v: 1,
    ops: [
      { op: "router_mode", mode: "ZOOMING" },
      { op: "zoom", step: 1 },
      { op: "zoom", step: -1 },
      { op: "reset_view", mode: "IDLE" },
    ],
  };

  const first = page.lwApplyChannel("interaction", log);
  const second = page.lwApplyChannel("interaction", log);

  assert.equal(first.error, null);
  assert.equal(second.error, null);
  assert.equal(calls.range.length, 0,
    "no setVisibleLogicalRange ran while replaying the log");
});

// Q-96 / D5: the tz apply is durable state too. Applying the whole log twice
// must not write the logical range — the tickMarkFormatter apply already
// invalidates the tick cache, so a replay never moves a frame the bar
// envelope (or the user) just landed. Before the fix the applyTz range
// re-assert wrote the range on every pass.
test("(F) replaying a tz log twice never rewrites the logical range", () => {
  const { page, calls } = boot();
  seedBars(page, 60);
  calls.range.length = 0;
  const utcLabel = page.lwFormatTick(1700000000);

  const log = {
    v: 1,
    ops: [
      { op: "set_timezone", mode: "Eastern Time" },
      { op: "router_mode", mode: "ZOOMING" },
      { op: "zoom", step: 1 },
      { op: "reset_view", mode: "IDLE" },
    ],
  };

  const first = page.lwApplyChannel("interaction", log);
  const second = page.lwApplyChannel("interaction", log);

  assert.equal(first.error, null);
  assert.equal(second.error, null);
  assert.equal(calls.range.length, 0,
    "no setVisibleLogicalRange ran while replaying the log");
  assert.equal(page.lwTzMode(), "Eastern Time");
  assert.equal(page.lwFormatTick(1700000000), "11/14 17:13",
    "ET labels are live after the replay");
  assert.notEqual(page.lwFormatTick(1700000000), utcLabel,
    "the label moved off UTC");
});

// ── Q-91 adversarial battery: per-op isolation in applyChannel ─────────────
//
// applyChannel("interaction") drives five independent stages per op
// (set_timezone / router-state write / symbol_change side effects /
// syncControlState / applyRouterOp). These cases pin the D2 contract: one
// throwing stage must not skip another stage or the rest of the channel.
// Before the fix the whole channel was aborted by the first throw, losing the
// later tz apply and the latch drive.

test("(G) a throwing syncControlState still applies tz and the final latch", () => {
  const { page, els, windowStub } = boot();
  const btn = els["control-magnifier"];
  const interaction = windowStub.LwInteraction;
  const realSync = interaction.syncControlState;
  let throwsLeft = 1;
  interaction.syncControlState = function (op) {
    if (throwsLeft > 0) {
      throwsLeft -= 1;
      throw new Error("latch boom");
    }
    return realSync.call(this, op);
  };

  let result;
  try {
    result = page.lwApplyChannel("interaction", {
      v: 1,
      ops: [
        { op: "router_mode", mode: "ZOOMING" },
        { op: "router_mode", mode: "ZOOMING" },
        { op: "set_timezone", mode: "Eastern Time" },
        { op: "router_mode", mode: "IDLE" },
      ],
    });
  } finally {
    interaction.syncControlState = realSync;
  }

  assert.match(result.error, /syncControlState/,
    "the error names the throwing stage");
  assert.match(result.error, /latch boom/,
    "the exception is reported, not swallowed");
  assert.equal(page.lwTzMode(), "Eastern Time",
    "the later set_timezone op still applied");
  assert.equal(btn.getAttribute("aria-pressed"), "false",
    "the final latch op still drove the cluster");
  assert.equal(result.applied, 3,
    "every op that completed every stage counts (the thrower does not)");
});

test("(G) a throwing applyRouterOp does not leave the magnifier unlatched", () => {
  const { page, els, windowStub } = boot();
  const btn = els["control-magnifier"];
  const gestures = windowStub.LwGestures;
  const realApply = gestures.applyRouterOp;
  let throwsLeft = 1;
  gestures.applyRouterOp = function (op) {
    if (throwsLeft > 0) {
      throwsLeft -= 1;
      throw new Error("router boom");
    }
    return realApply.call(this, op);
  };

  let result;
  try {
    result = page.lwApplyChannel("interaction", {
      v: 1,
      ops: [
        { op: "zoom", step: 1 },        // the throwing gesture forward
        { op: "router_mode", mode: "ZOOMING" },
      ],
    });
  } finally {
    gestures.applyRouterOp = realApply;
  }

  assert.match(result.error, /applyRouterOp/,
    "the error names the throwing stage");
  assert.match(result.error, /router boom/);
  assert.equal(btn.getAttribute("aria-pressed"), "true",
    "the latch op after the throw still set the magnifier");
  assert.equal(page.lwGestureState().panZoomSuppressed, true,
    "the later router op still reached the gesture layer");
  assert.equal(result.applied, 1,
    "the throwing op is not applied; the clean latch op is");
});

// ── Q-92 / D1: commit the snapshot only after the series accepted the rows ──

// Seed a volume replace through the real ops path, keeping times inside the
// candle window so one visible-range override prices both series.
function seedVolumeRows(page, n, base, value) {
  const ts = [];
  const values = [];
  for (let i = 0; i < n; i++) {
    ts.push(base + i * 300);
    values.push(value + i);
  }
  const result = page.lwApplyOps({
    v: 1,
    ops: [{ op: "set_volume", series: "volume", cols: { ts, value: values } }],
  });
  assert.equal(result.error, null, "volume seed applies");
  return { ts, values };
}

function candleReplaceOp(ts) {
  return {
    op: "set_bars",
    series: "candles",
    cols: {
      ts,
      open: ts.map((_, i) => 101 + i),
      high: ts.map((_, i) => 102 + i),
      low: ts.map((_, i) => 100 + i),
      close: ts.map((_, i) => 101.5 + i),
    },
  };
}

test("(D1) a throwing candle setData commits neither snapshot nor series", () => {
  const { page } = boot();
  seedBars(page, 10);
  const candles = page.lwHandles().candles;
  const oldRows = candles._rows.slice();
  const oldLen = page.lwSnapshot().candles.length;
  const oldNewest = page.lwVisibleRange().newestSlot;
  assert.equal(oldLen, 10);

  const realSetData = candles.setData;
  candles.setData = () => { throw new Error("candle setData boom"); };

  const ts = [17000003000, 17000003300, 17000003600];
  const result = page.lwApplyOps({ v: 1, ops: [candleReplaceOp(ts)] });

  assert.match(result.error, /candle setData boom/,
    "the throwing replace is reported");
  assert.equal(page.lwSnapshot().candles.length, oldLen,
    "the snapshot keeps the old rows");
  assert.equal(page.lwVisibleRange().newestSlot, oldNewest,
    "the newest slot is unchanged");
  assert.deepEqual(candles._rows, oldRows,
    "the series never received the rejected rows");

  candles.setData = realSetData;
});

test("(D1) after a failed replace a later update_bar keeps snapshot and series in step", () => {
  const { page } = boot();
  seedBars(page, 10);
  const candles = page.lwHandles().candles;

  const realSetData = candles.setData;
  candles.setData = () => { throw new Error("candle setData boom"); };
  const rejected = page.lwApplyOps({
    v: 1,
    ops: [candleReplaceOp([17000003000, 17000003300, 17000003600])],
  });
  assert.match(rejected.error, /candle setData boom/);
  candles.setData = realSetData;

  // The rejected rows are 3 phantom slots in the broken shape; the live tick
  // lands on the first phantom time, so the series and the snapshot diverge.
  const tick = page.lwApplyOps({
    v: 1,
    ops: [{
      op: "update_bar",
      series: "candles",
      cols: {
        ts: [17000003000], open: [101], high: [102], low: [100], close: [101.5],
      },
    }],
  });
  assert.equal(tick.error, null);

  const snap = page.lwSnapshot().candles;
  const rows = candles._rows;
  assert.equal(snap.length, rows.length,
    "the snapshot and the series carry the same bar count");
  assert.equal(snap[snap.length - 1].time, rows[rows.length - 1].time,
    "both end on the same bar");
});

test("(D1) a throwing volume setData leaves volume state; the candle replace lands", () => {
  const { page, fakeChart } = boot();
  seedBars(page, 10);
  const seeded = seedVolumeRows(page, 5, 1700000000, 100);
  const scale = fakeChart.timeScale();
  const realGetVisibleRange = scale.getVisibleRange;
  scale.getVisibleRange = () => ({
    from: seeded.ts[0], to: seeded.ts[seeded.ts.length - 1],
  });

  try {
    const beforeVolume = page.lwSnapshot().volume;
    const beforeRange = page.lwVolumeRange();
    assert.ok(beforeRange.maxValue > 100, "the seeded pane prices its bars");
    const volume = page.lwHandles().volume;
    const oldSeriesRows = volume._rows.slice();
    const realSetData = volume.setData;
    volume.setData = () => { throw new Error("volume setData boom"); };

    const candleTs = [17000003000, 17000003300, 17000003600];
    const result = page.lwApplyOps({
      v: 1,
      ops: [
        {
          op: "set_volume",
          series: "volume",
          cols: {
            ts: seeded.ts.slice(), value: [200, 300, 400, 500, 600],
          },
        },
        candleReplaceOp(candleTs),
      ],
    });

    assert.match(result.error, /volume setData boom/,
      "the throwing volume op is reported");
    assert.deepEqual(page.lwSnapshot().volume, beforeVolume,
      "the volume snapshot is untouched");
    assert.deepEqual(page.lwVolumeRange(), beforeRange,
      "the pane range is unchanged");
    assert.deepEqual(volume._rows, oldSeriesRows,
      "the volume series kept its old rows");
    assert.equal(page.lwSnapshot().candles.length, 3,
      "the candle replace later in the envelope landed");
    assert.equal(page.lwHandles().candles._rows.length, 3,
      "the candle series really received the new rows");

    volume.setData = realSetData;
  } finally {
    scale.getVisibleRange = realGetVisibleRange;
  }
});

test("(D1) the volume provider reads the pending rows during setData", () => {
  const { page, fakeChart } = boot();
  seedBars(page, 5);
  const seeded = seedVolumeRows(page, 5, 1700000000, 100);
  const scale = fakeChart.timeScale();
  const realGetVisibleRange = scale.getVisibleRange;
  scale.getVisibleRange = () => ({
    from: seeded.ts[0], to: seeded.ts[seeded.ts.length - 1],
  });

  try {
    const volume = page.lwHandles().volume;
    const realSetData = volume.setData;
    let seenDuring = null;
    volume.setData = function (rows) {
      seenDuring = page.lwVolumeRange();
      return realSetData.call(this, rows);
    };

    const result = page.lwApplyOps({
      v: 1,
      ops: [{
        op: "set_volume",
        series: "volume",
        cols: {
          ts: seeded.ts.slice(), value: [200, 300, 400, 500, 600],
        },
      }],
    });
    assert.equal(result.error, null);

    const expected = { minValue: 0, maxValue: 600 * 1.1 };
    assert.deepEqual(seenDuring, expected,
      "the provider called inside setData sees the NEW rows' ceiling");
    assert.deepEqual(page.lwVolumeRange(), expected,
      "the committed snapshot prices the same range");

    volume.setData = realSetData;
  } finally {
    scale.getVisibleRange = realGetVisibleRange;
  }
});

test("(G) a bad set_timezone is terminal for its op; the channel continues", () => {
  const { page } = boot();

  const result = page.lwApplyChannel("interaction", {
    v: 1,
    ops: [
      { op: "set_timezone", mode: "Mars Time" },
      { op: "router_mode", mode: "ZOOMING" },
    ],
  });

  assert.match(result.error, /set_timezone/,
    "the error names the terminal stage");
  assert.match(result.error, /Mars Time/);
  assert.equal(page.lwTzMode(), "UTC", "the bad tz never applied");
  assert.equal(page.lwRouterState().mode, "ZOOMING",
    "the next op in the envelope still landed (no early return)");
  assert.equal(result.applied, 1,
    "the rejected tz op does not count; the router op does");

  // Terminal means terminal: a lone bad tz op must not leak its `mode` key
  // into routerState.mode either.
  page.lwApplyChannel("interaction", {
    v: 1,
    ops: [{ op: "set_timezone", mode: "Mars Time" }],
  });
  assert.equal(page.lwRouterState().mode, "ZOOMING",
    "the bad tz op's mode never reached the router state");
});

// ── Q-94 / D4: a zoom or pan pressed mid-drag cancels the selection ────────
//
// Before the fix a press while a magnifier selection was live left the band
// painted: the press moved the viewport once, then the eventual release
// applied the stale rectangle again (a second range change) and re-pinned the
// price scale. The cancel is funneled through the mutators (zoom /
// fitAndFollow / goToRealtime) plus the four viewport keys, so every entry —
// cluster, keyboard, Reset, chevron — obeys one rule. The press is never
// ignored: it still moves the view once, exactly like Reset/Esc already
// cancel. The magnifier button and fitToWidth() are deliberate exceptions.

const D4_CASES = [
  {
    name: "a control-zoom-in click",
    drive(els) {
      els["control-zoom-in"].click();
    },
  },
  {
    name: "a '-' keydown",
    drive(els) {
      els.chart.fire("keydown", { key: "-", preventDefault() {} });
    },
  },
  {
    name: "an ArrowLeft keydown",
    drive(els) {
      els.chart.fire("keydown", { key: "ArrowLeft", preventDefault() {} });
    },
  },
];

for (const item of D4_CASES) {
  test("(D4) " + item.name + " mid-drag cancels the selection: one change, inert release", () => {
    const { page, els, calls } = boot();
    seedBars(page, 60);
    enterZoom(page);
    els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
    els.chart.fire("pointermove", { clientX: 200, clientY: 200 });
    assert.ok(page.lwZoomProbe().selection, "the drag is live");
    assert.ok(page.lwZoomProbe().band, "the band is painted");
    calls.range.length = 0;

    item.drive(els);

    assert.equal(calls.range.length, 1,
      "exactly one range change from the press");
    assert.equal(page.lwZoomProbe().selection, null,
      "the selection is cancelled");
    assert.equal(page.lwZoomProbe().band, null, "the band is removed");

    els.chart.fire("pointerup", { clientX: 200, clientY: 200 });
    assert.equal(calls.range.length, 1,
      "the following release adds no range change");
    assert.equal(page.lwHandles().candles._autoscaleProvider(), null,
      "the following release adds no price pin");
  });
}

// ── D3: a release outside the window must not strand the selection ─────────
//
// The chart-bound `pointerup` never fires when the drag leaves the window and
// releases there, so the band stayed painted and the next press started from
// a stale origin. Pointer capture is the primary guard (press captures, the
// one teardown funnel releases); the buttons:0 move is the net; losing the
// capture cancels rather than applies.

test("(D3) pointerdown captures; pointerup applies once, releases and clears the band", () => {
  const { page, els, calls, pointerCalls } = boot();
  seedBars(page, 60);
  enterZoom(page);
  calls.range.length = 0;
  pointerCalls.length = 0;

  els.chart.fire("pointerdown", { clientX: 100, clientY: 100, pointerId: 7 });
  assert.deepEqual(pointerCalls, [{ kind: "capture", pointerId: 7 }],
    "the press captured the pointer");
  assert.ok(page.lwZoomProbe().selection, "the drag is live");

  els.chart.fire("pointermove", {
    clientX: 200, clientY: 200, pointerId: 7, buttons: 1,
  });
  assert.equal(calls.range.length, 0, "a held move keeps painting");
  assert.ok(page.lwZoomProbe().band, "the band is painted");

  els.chart.fire("pointerup", { clientX: 200, clientY: 200, pointerId: 7 });

  assert.equal(calls.range.length, 1, "the release applies the zoom exactly once");
  assert.deepEqual(calls.range[0], { from: 10, to: 20 });
  assert.deepEqual(pointerCalls, [
    { kind: "capture", pointerId: 7 },
    { kind: "release", pointerId: 7 },
  ], "the one funnel released the capture");
  assert.equal(page.lwZoomProbe().band, null, "the band clears on release");
  assert.equal(page.lwZoomProbe().selection, null, "the selection is dropped");
});

test("(D3) lostpointercapture mid-drag cancels: no view change, no pin, later release inert", () => {
  const { page, els, calls } = boot();
  seedBars(page, 60);
  enterZoom(page);
  const before = page.lwVisibleRange().range;
  calls.range.length = 0;

  els.chart.fire("pointerdown", { clientX: 100, clientY: 100, pointerId: 9 });
  els.chart.fire("pointermove", {
    clientX: 200, clientY: 200, pointerId: 9, buttons: 1,
  });
  assert.ok(page.lwZoomProbe().selection, "the drag is live");

  els.chart.fire("lostpointercapture", { pointerId: 9 });

  assert.equal(page.lwZoomProbe().selection, null, "capture loss drops the drag");
  assert.equal(page.lwZoomProbe().band, null, "the band is removed");
  assert.deepEqual(page.lwVisibleRange().range, before, "the view is untouched");
  assert.equal(calls.range.length, 0, "capture loss never applies the drag");
  assert.equal(page.lwHandles().candles._autoscaleProvider(), null,
    "capture loss never pins the price scale");

  els.chart.fire("pointerup", { clientX: 200, clientY: 200, pointerId: 9 });
  assert.equal(calls.range.length, 0, "the later pointerup is inert");
});

test("(D3) pointermove with buttons: 0 completes the lost release once", () => {
  const { page, els, calls, pointerCalls } = boot();
  seedBars(page, 60);
  enterZoom(page);
  calls.range.length = 0;
  pointerCalls.length = 0;

  els.chart.fire("pointerdown", { clientX: 100, clientY: 100, pointerId: 11 });
  els.chart.fire("pointermove", {
    clientX: 200, clientY: 200, pointerId: 11, buttons: 0,
  });

  assert.equal(calls.range.length, 1,
    "the explicit released button completes the gesture");
  assert.deepEqual(calls.range[0], { from: 10, to: 20 });
  assert.equal(page.lwZoomProbe().selection, null, "the selection is dropped");
  assert.equal(page.lwZoomProbe().band, null, "the band is removed");
  assert.deepEqual(pointerCalls, [
    { kind: "capture", pointerId: 11 },
    { kind: "release", pointerId: 11 },
  ], "completing the gesture releases the capture");

  els.chart.fire("pointerup", { clientX: 200, clientY: 200, pointerId: 11 });
  assert.equal(calls.range.length, 1, "the following pointerup is inert");
});

test("(D3) pointermove without buttons keeps painting (synthetic events)", () => {
  const { page, els, calls } = boot();
  seedBars(page, 60);
  enterZoom(page);
  calls.range.length = 0;

  els.chart.fire("pointerdown", { clientX: 100, clientY: 100 });
  els.chart.fire("pointermove", { clientX: 150, clientY: 150 });

  assert.equal(page.lwZoomProbe().selection.startX, 100,
    "the drag is still live");
  assert.equal(page.lwZoomProbe().band.width, "50px", "the band follows the move");
  assert.equal(calls.range.length, 0, "no range is applied mid-drag");

  els.chart.fire("pointermove", { clientX: 200, clientY: 200 });
  assert.equal(page.lwZoomProbe().band.width, "100px", "moves keep painting");
});
