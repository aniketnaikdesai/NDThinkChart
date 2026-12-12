"""P22-T2 (D62 apply leg): set_timezone op, fan-out, persistence round-trip.

T2-AC1 (unit): ``set_timezone`` publishes one ``{"op": "set_timezone",
"mode"}`` op on the existing interaction channel for both modes; the op
survives a page-ready replay; no ``runJavaScript`` path is added; the bar
``send_ops`` log is untouched.
T2-AC2 (integration): flipping the toggle reaches the main view plus every
pop-out view (red pre-fix: the toggle was a silent no-op — no
``set_timezone`` existed anywhere in ``ui/``).
T2-AC3 (integration): the flipped choice persists; a restarted window
restores it for the main view and seeds new pop-out creation (D49.6
threading intact).

Q-81 adds the boot half: a restored mode is the FIRST interaction op at
view construction (main view and pop-outs), so the page's first painted
frame carries the restored zone instead of booting UTC.

Label-shift correctness is P22-T3's tests, not these.
"""

from __future__ import annotations

import inspect
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

LWC_DIR = Path(__file__).resolve().parent.parent / "chart_assets" / "lwc"


@pytest.fixture()
def memory_settings(monkeypatch):
    """Isolate QSettings: one in-memory store shared by every window here."""
    import ui.main_window as mw_mod

    class _MemorySettings:
        store: dict = {}

        def __init__(self, *args, **kwargs):
            pass

        def value(self, key, default=None, **kwargs):
            val = type(self).store.get(key, default)
            coerce = kwargs.get("type")
            if coerce is not None and val is not None:
                try:
                    return coerce(val)
                except (TypeError, ValueError):
                    return val
            return val

        def setValue(self, key, val):
            type(self).store[key] = val

    _MemorySettings.store.clear()
    monkeypatch.setattr(mw_mod, "QSettings", _MemorySettings)
    return _MemorySettings.store


@pytest.fixture()
def make_window(monkeypatch, tmp_path, qapp, memory_settings):
    """Factory for offscreen MainWindows with no live TWS connection."""
    monkeypatch.setenv("DB_PATH", str(tmp_path / "p22_t2_tz.db"))
    from ibkr.client import IBApiClient

    monkeypatch.setattr(IBApiClient, "connect", lambda self, *a, **k: None)
    monkeypatch.setattr(IBApiClient, "run", lambda self: None)
    from ui.main_window import MainWindow

    created: list = []

    def _make():
        win = MainWindow()
        created.append(win)
        return win

    yield _make

    for win in created:
        for popout in list(getattr(win, "_popouts", [])):
            try:
                popout.close()
            except Exception:
                pass
        try:
            win.close()
        except Exception:
            pass


def test_p22_t2_ac1_set_timezone_op_and_replay(qapp):
    """set_timezone emits the tz op on the interaction channel; replay kept."""
    from ui.lwc_view import LwcChartView

    view = LwcChartView(tz_offset=0.0)
    # No restored label supplied: the page's UTC boot default is already the
    # correct first frame, so construction manufactures no op (Q-81).
    assert view.interaction_ops == []

    view.set_timezone("UTC")
    assert view.tz_offset == 0
    assert view.interaction_ops[-1] == {"op": "set_timezone", "mode": "UTC"}

    view.set_timezone("Eastern Time")
    assert view.tz_offset != 0
    assert view.interaction_ops[-1] == {
        "op": "set_timezone", "mode": "Eastern Time",
    }

    with pytest.raises(ValueError):
        view.set_timezone("Mars Time")

    # No runJavaScript call added — the op rides the existing bridge.
    assert "runJavaScript(" not in inspect.getsource(LwcChartView.set_timezone)

    # Bar send_ops path untouched: the bar replay log carries no tz op.
    assert all(
        op.get("op") != "set_timezone" for op in view.bridge.replay_log()
    )

    # Replay preserves the durable tz state after page-ready (D122): the
    # interaction channel supersedes by durable key, so exactly the latest
    # mode replays and the superseded UTC op does not.
    carried: list = []
    view.bridge.channelOpsJson.connect(carried.append)
    try:
        view.bridge.handle_page_ready()
    finally:
        view.bridge.channelOpsJson.disconnect(carried.append)
    seen: list = []
    for payload in carried:
        env = json.loads(payload)
        if env.get("channel") == "interaction":
            seen.extend(env["ops"])
    timezone_ops = [op for op in seen if op.get("op") == "set_timezone"]
    assert timezone_ops == [
        {"op": "set_timezone", "mode": "Eastern Time"}
    ], "the replay did not carry exactly the latest durable tz op"


# ── Q-81: boot-deterministic timezone ────────────────────────────────────────

PAGE_DRIVER = r"""
const lwcDir = process.argv[2];
const payload = JSON.parse(process.argv[3]);
const state = { range: null, count: 0 };
function fakeScale() {
  return {
    getVisibleLogicalRange() { return state.range; },
    setVisibleLogicalRange(r) {
      state.range = { from: Number(r.from), to: Number(r.to) };
    },
    getVisibleRange() { return null; },
    fitContent() {
      if (state.count > 0) state.range = { from: 0, to: state.count - 1 };
    },
    applyOptions() {},
    options() { return { barSpacing: 8 }; },
  };
}
function fakeSeries() {
  return {
    _rows: [],
    setData(rows) {
      this._rows = rows;
      state.count = rows.length;
      state.range = { from: 0, to: rows.length - 1 };
    },
    update(row) {
      this._rows.push(row);
      state.count = this._rows.length;
    },
    applyOptions() {},
  };
}
function fakeChart() {
  const scale = fakeScale();
  return {
    timeScale() { return scale; },
    addSeries() { return fakeSeries(); },
    addCandlestickSeries() { return fakeSeries(); },
    addLineSeries() { return fakeSeries(); },
    addAreaSeries() { return fakeSeries(); },
    addHistogramSeries() { return fakeSeries(); },
    priceScale() { return { applyOptions() {} }; },
    resize() {},
    applyOptions() {},
  };
}
globalThis.LightweightCharts = { createChart() { return fakeChart(); },
  CandlestickSeries: {}, LineSeries: {}, AreaSeries: {}, HistogramSeries: {} };
globalThis.document = { readyState: "complete", title: "",
  getElementById() { return { clientWidth: 960, clientHeight: 850,
    addEventListener() {},
    getBoundingClientRect() { return { width: 960, height: 850 }; } }; },
  addEventListener() {} };
globalThis.window = {};
for (const n of ["LwInteraction", "LwAlarms", "LwPrimitives", "LwOverlays",
                 "LwStudies", "LwGestures"])
  globalThis.window[n] = { bind() {} };
globalThis.window.LwEnvelope = require(lwcDir + "/envelope.js");
require(lwcDir + "/chart.js");
const page = globalThis.window;
const times = payload.times;
// The restored mode is the HEAD of the replayed interaction log, applied
// before the rows: the very first frame with data already uses the zone.
page.lwApplyChannel("interaction",
  { v: 1, channel: "interaction", ops: payload.ops });
const same = (v) => times.map(() => v);
page.lwApplyOps({ v: 1, ops: [{ op: "set_bars", series: "candles",
  cols: { ts: times.slice(), open: same(100), high: same(101),
          low: same(99), close: same(100.5) } }] });
const probe = page.lwAxisProbe();
console.log(JSON.stringify({
  tzMode: probe.tzMode,
  tzOffset: probe.tzOffset,
  firstLabel: probe.firstLabel,
  labels: times.map((t) => page.lwFormatTick(t)),
}));
"""


def test_q81_boot_seed_is_the_first_interaction_op(qapp):
    """A restored mode is op #1 at construction; bare views stay empty."""
    from ui.lwc_view import LwcChartView

    utc = LwcChartView(tz_offset=0.0, tz_mode="UTC")
    assert utc.interaction_ops[:1] == [
        {"op": "set_timezone", "mode": "UTC"}]

    eastern = LwcChartView(tz_offset=14400.0, tz_mode="Eastern Time")
    assert eastern.interaction_ops[:1] == [
        {"op": "set_timezone", "mode": "Eastern Time"}]
    # The D49.6 restored stamp is kept verbatim; the seed changes no offset.
    assert eastern.tz_offset == 14400.0

    # A pop-out persists only the offset (D49.6), so the mode comes from it.
    from ui.popout_window import popout_view

    popout = popout_view(tz_offset=18000.0)
    try:
        assert popout.interaction_ops[:1] == [
            {"op": "set_timezone", "mode": "Eastern Time"}]
        assert popout.editable is False
    finally:
        popout.close()

    with pytest.raises(ValueError):
        LwcChartView(tz_offset=0.0, tz_mode="Mars Time")


def test_q81_build_main_chart_view_threads_the_restored_label(qapp):
    """The main-view builder seeds the label it was handed, UTC included."""
    from ui.main_window import build_main_chart_view

    utc = build_main_chart_view(tz_offset=0.0, tz_mode="UTC")
    try:
        assert utc.interaction_ops[:1] == [
            {"op": "set_timezone", "mode": "UTC"}]
    finally:
        utc.close()

    eastern = build_main_chart_view(tz_offset=14400.0,
                                    tz_mode="Eastern Time")
    try:
        assert eastern.interaction_ops[:1] == [
            {"op": "set_timezone", "mode": "Eastern Time"}]
    finally:
        eastern.close()


def test_q81_restored_choice_seeds_main_and_popout(
    make_window, qapp, memory_settings
):
    """A restarted window's main view AND new pop-outs boot in the zone."""
    from ui.main_window import TIMEZONE_SETTING_KEY, _eastern_offset

    memory_settings[TIMEZONE_SETTING_KEY] = "Eastern Time"
    win = make_window()
    qapp.processEvents()

    assert win.tz_combo.currentText() == "Eastern Time"
    assert win._tz_offset == _eastern_offset()
    assert win.chart_panel.interaction_ops[:1] == [
        {"op": "set_timezone", "mode": "Eastern Time"}]

    win._current_symbol = "AAPL"
    win._current_tf = "5 mins"
    win._open_popout()
    qapp.processEvents()
    assert win._popouts[-1].chart.interaction_ops[:1] == [
        {"op": "set_timezone", "mode": "Eastern Time"}]
    assert win._popouts[-1].chart.tz_offset == win._tz_offset

    # A persisted UTC choice seeds the other direction explicitly.
    memory_settings[TIMEZONE_SETTING_KEY] = "UTC"
    restarted = make_window()
    qapp.processEvents()
    assert restarted.chart_panel.interaction_ops[:1] == [
        {"op": "set_timezone", "mode": "UTC"}]


def test_q81_page_probe_reports_restored_zone_on_first_frame(
    tmp_path, qapp
):
    """The replayed seed is in effect before the first row renders."""
    from ui.lwc_view import LwcChartView

    view = LwcChartView(tz_offset=18000.0, tz_mode="Eastern Time")
    try:
        ops = view.interaction_ops
    finally:
        view.close()
    assert ops[:1] == [{"op": "set_timezone", "mode": "Eastern Time"}]

    node = shutil.which("node")
    assert node is not None, "node is required (test_command runs node --test)"
    stamp = int(datetime(2026, 11, 2, 13, 30, tzinfo=timezone.utc).timestamp())
    driver = tmp_path / "q81_tz_boot_driver.js"
    driver.write_text(PAGE_DRIVER)
    proc = subprocess.run(
        [node, str(driver), str(LWC_DIR),
         json.dumps({"times": [stamp], "ops": ops})],
        capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 0, f"node driver failed: {proc.stderr[-2000:]}"
    page = json.loads(proc.stdout)
    assert page["tzMode"] == "Eastern Time"
    assert page["firstLabel"] == "11/02 08:30"
    assert page["labels"] == [datetime.fromtimestamp(
        stamp, tz=ZoneInfo("America/New_York")).strftime("%m/%d %H:%M")]


def test_p22_t2_ac2_flip_fans_out_to_main_and_popouts(make_window, qapp):
    """The toggle flip reaches the main view plus every pop-out view."""
    win = make_window()
    win._current_symbol = "AAPL"
    win._current_tf = "5 mins"
    win._open_popout()
    win._open_popout()
    assert len(win._popouts) == 2
    qapp.processEvents()

    # Real toggle path: the combo signal drives _on_tz_changed.
    win.tz_combo.setCurrentText("UTC")
    qapp.processEvents()

    assert win._tz_offset == 0
    assert win.chart_panel.interaction_ops[-1] == {
        "op": "set_timezone", "mode": "UTC",
    }
    for popout in win._popouts:
        assert popout.chart.interaction_ops[-1] == {
            "op": "set_timezone", "mode": "UTC",
        }
        assert popout.chart.tz_offset == 0

    win.tz_combo.setCurrentText("Eastern Time")
    qapp.processEvents()

    from ui.main_window import _eastern_offset

    assert win._tz_offset == _eastern_offset()
    assert win.chart_panel.interaction_ops[-1] == {
        "op": "set_timezone", "mode": "Eastern Time",
    }
    for popout in win._popouts:
        assert popout.chart.interaction_ops[-1] == {
            "op": "set_timezone", "mode": "Eastern Time",
        }
        assert popout.chart.tz_offset == win._tz_offset


def test_p22_t2_ac3_persisted_choice_restores(
    make_window, qapp, memory_settings
):
    """Flip, restart: the persisted mode restores and seeds pop-outs."""
    from ui.main_window import TIMEZONE_SETTING_KEY

    win = make_window()
    win.tz_combo.setCurrentText("UTC")
    qapp.processEvents()
    assert memory_settings.get(TIMEZONE_SETTING_KEY) == "UTC"

    # "Restart": a fresh window over the same persisted settings.
    restarted = make_window()
    qapp.processEvents()
    assert restarted.tz_combo.currentText() == "UTC"
    assert restarted._tz_offset == 0
    assert restarted.chart_panel.tz_offset == 0

    # New pop-outs are created with the persisted choice (D49.6 intact).
    restarted._current_symbol = "AAPL"
    restarted._current_tf = "5 mins"
    restarted._open_popout()
    qapp.processEvents()
    assert restarted._popouts
    assert restarted._popouts[-1].chart.tz_offset == 0
