// historical_row.test.js — P31-03 / S-P31-8: the completed row the page can
// apply. Boots the REAL chart.js against a fake Lightweight Charts whose
// `series.update` throws for a time older than the series' last (the bundled
// library's own guard, which `applyOps`' caller catches around the whole
// envelope), and asserts the FAKE SERIES STATE — never `lwSnapshot()`, which
// `upsertRow` updates BEFORE `update()` throws (RC-14).
//
// Cases (the wave file's P31-T3-10..-12):
//   (a) the rejected live shape throws, aborts the rest of the envelope and
//       leaves the 12:00 row uncorrected and the volume series untouched;
//   (b) the P31-01 set_bars + set_volume replace applies the corrected row,
//       volume and partial marker without calling `update`;
//   (c) [update_bar(12:01), set_bars(rows)] lands as the replace (the staged
//       tick is superseded; no older-time update is ever applied).
const { describe, it, beforeEach } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");

const DIR = __dirname;
const read = (name) => readFileSync(path.join(DIR, name), "utf8");

// ── fake Lightweight Charts ────────────────────────────────────────────────
// The only extra behaviour over chart.test.js's fake is the guard that is the
// point of this suite: `update` refuses a time older than the series' last.
const _scale = { range: null };
const _chartState = { count: 0 };

function _fakeTimeScale() {
  return {
    getVisibleLogicalRange() {
      const r = _scale.range;
      return r ? { from: r.from, to: r.to } : null;
    },
    setVisibleLogicalRange(r) {
      _scale.range = { from: Number(r.from), to: Number(r.to) };
    },
    getVisibleRange() { return null; },
    fitContent() {
      if (_chartState.count > 0) _scale.range = { from: 0, to: _chartState.count - 1 };
    },
    applyOptions() {},
    options() { return {}; },
  };
}

function _fakeSeries() {
  return {
    _rows: [],
    _markers: [],
    updateCalls: [],
    setData(rows) {
      this._rows = rows.slice();
      _chartState.count = this._rows.length;
      _scale.range = { from: 0, to: this._rows.length - 1 };
    },
    update(row) {
      const last = this._rows.length ? this._rows[this._rows.length - 1].time : null;
      this.updateCalls.push(row);
      if (row && last !== null && row.time < last) {
        // The shipped bundle's guard; `applyOps`' caller catches it and the
        // remaining ops of the envelope are lost.
        throw new Error(
          `Cannot update oldest data, last time=${last}, new time=${row.time}`);
      }
      if (row && (last === null || row.time > last)) {
        this._rows.push(row);
        _chartState.count = this._rows.length;
      } else if (row && row.time === last) {
        this._rows[this._rows.length - 1] = row;
      }
    },
    applyOptions() {},
  };
}

function _fakeChart() {
  const scale = _fakeTimeScale();
  return {
    timeScale() { return scale; },
    addSeries() { return _fakeSeries(); },
    addCandlestickSeries() { return _fakeSeries(); },
    addLineSeries() { return _fakeSeries(); },
    addAreaSeries() { return _fakeSeries(); },
    addHistogramSeries() { return _fakeSeries(); },
    priceScale() { return { applyOptions() {} }; },
    resize() {},
    fitContent() {
      if (_chartState.count > 0) _scale.range = { from: 0, to: _chartState.count - 1 };
    },
    applyOptions() {},
  };
}

const _fakeEl = {
  clientWidth: 960,
  clientHeight: 850,
  _listeners: {},
  addEventListener(type, fn) { this._listeners[type] = fn; },
  getBoundingClientRect() { return { width: 960, height: 850, top: 0, left: 0 }; },
};

globalThis.LightweightCharts = {
  createChart() { return _fakeChart(); },
  createSeriesMarkers(series, markers) {
    series._markers = markers.slice();
    return {
      setMarkers(next) { series._markers = next.slice(); },
    };
  },
  CandlestickSeries: {},
  LineSeries: {},
  AreaSeries: {},
  HistogramSeries: {},
};
globalThis.document = {
  readyState: "complete",
  title: "",
  getElementById() { return _fakeEl; },
  addEventListener() {},
};
globalThis.window = {};
for (const name of ["LwInteraction", "LwAlarms", "LwPrimitives",
  "LwOverlays", "LwStudies", "LwGestures"]) {
  globalThis.window[name] = { bind() {} };
}
const LwEnvelope = require("./envelope.js");
globalThis.window.LwEnvelope = LwEnvelope;
require("./chart.js");
const page = globalThis.window;

// 2026-06-01 12:00 ET and the forming 12:01 row.
const T_BAR = 1_780_329_600;
const T_FORMING = T_BAR + 60;
const SEED_BAR_CLOSE = 100.5;
const CORRECTED_CLOSE = 100.0;

function _handles() {
  const h = page.lwHandles();
  assert.ok(h.candles, "the real chart.js created its candle series");
  assert.ok(h.volume, "the real chart.js created its volume series");
  return h;
}

function _row(time, close, extra) {
  return Object.assign(
    { time, open: close - 1, high: close + 2, low: close - 3, close }, extra);
}

function _seed() {
  const { candles, volume } = _handles();
  candles.setData([]);
  volume.setData([]);
  candles.updateCalls = [];
  volume.updateCalls = [];
  const res = page.lwApplyOps({
    v: 1,
    ops: [
      {
        op: "set_bars", series: "candles",
        cols: {
          ts: [T_BAR, T_FORMING],
          open: [99.0, 100.5],
          high: [101.0, 102.0],
          low: [98.0, 100.0],
          close: [SEED_BAR_CLOSE, 101.0],
        },
      },
      {
        op: "set_volume", series: "volume",
        cols: { ts: [T_BAR, T_FORMING], value: [500, 50] },
      },
      { op: "set_partial", ts: T_FORMING, partial: true },
    ],
  });
  assert.equal(res.error, null, "the seed envelope applies");
  assert.equal(page.lwSnapshot().candles.length, 2);
  candles.updateCalls = [];
  volume.updateCalls = [];
  return { candles, volume };
}

function _byTime(series, time) {
  return series._rows.find((row) => row.time === time);
}

beforeEach(() => _seed());

// ── (a) the rejected shape fails at the page ───────────────────────────────
describe("P31-T3-10 / AC-D106.2: the rejected live shape", () => {
  it("throws for the older time, aborts the envelope, leaves the series uncorrected", () => {
    const { candles, volume } = _handles();
    let thrown = null;
    try {
      page.lwApplyOps({
        v: 1,
        ops: [
          {
            op: "update_bar", series: "candles",
            cols: { ts: [T_FORMING], open: [100.5], high: [102.2],
              low: [100.0], close: [101.2] },
          },
          {
            op: "update_bar", series: "candles",
            cols: { ts: [T_BAR], open: [99.0], high: [103.0],
              low: [97.0], close: [CORRECTED_CLOSE] },
          },
          {
            op: "update_bar", series: "volume",
            cols: { ts: [T_BAR], value: [1700] },
          },
        ],
      });
    } catch (err) {
      // The real page path is `lwBridge`'s slot, which catches around the
      // whole applyOps call; the direct probe propagates, so the test models
      // that catch and records the throw.
      thrown = err;
    }

    assert.ok(thrown, "the fake's guard threw");
    assert.match(String(thrown.message), /Cannot update oldest data/);
    // The assertion is the FAKE SERIES STATE, never lwSnapshot(): upsertRow
    // calls setSnapshot before update throws, so the snapshot is already
    // corrected and a snapshot assertion could never fail (RC-14).
    assert.equal(_byTime(candles, T_BAR).close, SEED_BAR_CLOSE,
      "the 12:00 candle still holds the pre-bar close");
    assert.equal(_byTime(candles, T_BAR).high, 101.0);
    assert.equal(_byTime(volume, T_BAR).value, 500,
      "the volume series is untouched (its op was lost with the envelope)");
    assert.equal(volume.updateCalls.length, 0);
    assert.equal(candles.updateCalls.length, 2,
      "the older-time upsert was attempted; the volume op was never reached");
    assert.equal(_byTime(candles, T_FORMING).time, T_FORMING,
      "the first (same-time) upsert still moved the forming row");
  });
});

// ── (b) the chosen shape applies with setData ──────────────────────────────
describe("P31-T3-11 / AC-D106.1 + AC-D106.3: the republish applies", () => {
  it("corrects the 12:00 row and volume and keeps the marker, with no update", () => {
    const { candles, volume } = _handles();
    const res = page.lwApplyOps({
      v: 1,
      ops: [
        {
          op: "set_bars", series: "candles",
          cols: {
            ts: [T_BAR, T_FORMING],
            open: [99.0, 100.5],
            high: [103.0, 102.2],
            low: [97.0, 100.0],
            close: [CORRECTED_CLOSE, 101.2],
          },
        },
        {
          op: "set_volume", series: "volume",
          cols: { ts: [T_BAR, T_FORMING], value: [1700, 50] },
        },
      ],
    });
    assert.equal(res.error, null);
    const corrected = _byTime(candles, T_BAR);
    assert.equal(corrected.close, CORRECTED_CLOSE);
    assert.equal(corrected.high, 103.0);
    assert.equal(corrected.low, 97.0);
    assert.equal(_byTime(volume, T_BAR).value, 1700);
    // The replace carries the forming row's own close (no row is appended) and
    // the marker still names it.
    assert.equal(_byTime(candles, T_FORMING).close, 101.2);
    assert.deepEqual(candles._markers.map((m) => m.time), [T_FORMING]);
    assert.equal(candles.updateCalls.length, 0, "update was never called");
    // The snapshot fold agrees (a secondary check for the green shape).
    const snapshotBar = page.lwSnapshot().candles.find((r) => r.time === T_BAR);
    assert.equal(snapshotBar.close, CORRECTED_CLOSE);
  });
});

// ── (c) the staged tick is superseded by the replace ───────────────────────
describe("P31-T3-12 / AC-D106.2: supersession in one envelope", () => {
  it("lands as the replace; no older-time update is applied", () => {
    const { candles } = _handles();
    const res = page.lwApplyOps({
      v: 1,
      ops: [
        {
          op: "update_bar", series: "candles",
          cols: { ts: [T_FORMING], open: [100.5], high: [102.4],
            low: [100.0], close: [101.5] },
        },
        {
          op: "set_bars", series: "candles",
          cols: {
            ts: [T_BAR, T_FORMING],
            open: [99.0, 100.5],
            high: [103.0, 102.4],
            low: [97.0, 100.0],
            close: [CORRECTED_CLOSE, 101.9],
          },
        },
      ],
    });
    assert.equal(res.error, null);
    // The replace wins over the staged tick: the page's final state is the
    // replace's rows, and no older-time update (12:00) was ever applied.
    assert.equal(_byTime(candles, T_BAR).close, CORRECTED_CLOSE);
    assert.equal(_byTime(candles, T_FORMING).close, 101.9);
    assert.equal(candles.updateCalls.length, 1);
    assert.equal(candles.updateCalls[0].time, T_FORMING,
      "only the staged same-time tick; the older row rides setData");
  });
});

// ── no shipped page asset is edited ────────────────────────────────────────
describe("P31-03 page asset fence", () => {
  it("the suite drives chart.js without editing it", () => {
    const src = read("chart.js");
    assert.ok(src.includes("function applyOps(env)"),
      "the real chart.js is the code under test");
    assert.ok(!src.includes("historical_row.test"),
      "chart.js carries no test hook");
  });
});
