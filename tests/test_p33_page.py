"""P33-3 page suite — D114 switch intent, D124 magnifier pin, D129 band clip
(P33-T9/T10/T12).

The D114 cases pin ``reset_interaction``'s unconditional ``symbol_change``
intent: a real switch publishes exactly one op from any router mode (the
``IDLE`` case is D114's defect), a same-symbol reload publishes none, and the
page's one-shot ``pendingSymbolChange`` is armed by that intent and consumed
by the new symbol's first ``candles_set`` (pin cleared, autoscale armed, drag
cancelled, viewport fitted).

The D124 cases drive a **real** magnifier drag on the real page and read the
rendered axis through one ``lwPriceProbe()`` call: the pin, the installed
provider's exact return, the ``autoScale``/``scaleMargins`` option reads, the
pane height and the rendered span (``coordinateToPrice(0)`` and
``coordinateToPrice(chart.panes()[0].getHeight())``). ``lwPricePinProbe()`` is
deliberately not used — it answers the provider by construction and never asks
the scale, which is how the frozen-autoscale defect passed before.

The D129 cases assert the service's clip ceiling on the newest bar's own span
(``AC-D129.1``/``AC-D129.2``), the unchanged zero-width gate (``AC-D129.3``)
and the amended renderer end edge (``end = min(end, (indices[-1] if indices
else n - 1) + 0.5)`` — the newest bar's right edge in logical-index space, not
the bar-count ``n - 0.5``). The renderer cases drive the load's **real** axis
(``session_regions(bars, bars, ...)``), exactly as ``LwcChartView`` passes its
own ``_bars``/``_plotted``: a synthetic axis is an axis the widget can never
supply and hides a bar-count clamp. The requirements-presence case
(``AC-D129.5``) proves the Analyst's in-place amendment without editing the
file.
"""

from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from datetime import datetime  # noqa: E402
from pathlib import Path  # noqa: E402

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    from backports.zoneinfo import ZoneInfo  # type: ignore

from data.models import Bar  # noqa: E402
from services import session_service as SS  # noqa: E402
from ui import lwc_host as LH  # noqa: E402
from ui import lwc_view as LV  # noqa: E402

# The ndt:// scheme must be registered before a QApplication exists.
LH.register_ndt_scheme()

REPO = Path(__file__).resolve().parent.parent
REQUIREMENTS = REPO / "docs" / "requirements" / "requirements.md"

MANUAL_D124 = (
    "manual: open the app on a Chromium box, drag the magnifier over a price "
    "span and confirm the right axis lands on the selection within one tick "
    "(G9); Reset restores the pane margins and Bollinger does not widen it"
)


def _ensure_app():
    """The session QApplication with a real argv[0] (Chromium needs it)."""
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication(["pytest"])
    return app


try:  # an engine-less box must still import this module (skip, never red)
    APP = _ensure_app() if LH.HAS_WEBENGINE else None
except Exception:  # pragma: no cover — QApplication could not be built
    APP = None

needs_webengine = pytest.mark.skipif(
    not LH.HAS_WEBENGINE or APP is None,
    reason="no QtWebEngine here — " + MANUAL_D124,
)


def _pump(app, ms: int) -> None:
    from PyQt6.QtCore import QEventLoop

    deadline = time.monotonic() + ms / 1000.0
    while time.monotonic() < deadline:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
        time.sleep(0.01)


def _wait_until(app, predicate, timeout_ms: int, what: str,
                host=None) -> None:
    from PyQt6.QtCore import QEventLoop

    deadline = time.monotonic() + timeout_ms / 1000.0
    while time.monotonic() < deadline:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
        try:
            if predicate():
                return
        except RuntimeError:
            pass
        time.sleep(0.01)
    diagnostics = "diagnostics unavailable"
    if host is not None:
        try:
            diagnostics = str(_run_js(host, "window.lwPriceProbe()", 3000))[:1500]
        except Exception:
            pass
    raise AssertionError(
        f"timed out after {timeout_ms} ms waiting for {what}"
        f" | probe: {diagnostics}"
    )


def _run_js(host, js: str, timeout_ms: int = 5000):
    from PyQt6.QtCore import QEventLoop, QTimer

    box = {}
    loop = QEventLoop()

    def done(result):
        box["result"] = result
        loop.quit()

    QTimer.singleShot(timeout_ms, loop.quit)
    host.page().runJavaScript(js, 0, done)
    loop.exec()
    assert "result" in box, (
        f"runJavaScript never called back within {timeout_ms} ms"
    )
    return box["result"]


def _layout_page(view) -> None:
    from PyQt6.QtCore import Qt

    view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    view.show()


def _drain(app, rounds: int = 3) -> None:
    from PyQt6.QtCore import QCoreApplication, QEvent, QEventLoop

    for _ in range(rounds):
        try:
            app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
            QCoreApplication.sendPostedEvents(
                None, int(QEvent.Type.DeferredDelete)
            )
            app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
        except Exception:  # pragma: no cover — teardown must never raise
            return


def _teardown_view(app, view) -> None:
    """Deterministically dismantle the real host (Q-15/Q-16)."""
    if view is None:
        return
    host = getattr(view, "_host", None)
    try:
        bridge = view.bridge
    except Exception:  # pragma: no cover
        bridge = None
    page = None
    if host is not None:
        for call in (getattr(host, "stop", None), getattr(host, "hide", None)):
            if call is not None:
                try:
                    call()
                except Exception:  # pragma: no cover
                    pass
        try:
            page = host.page()
        except Exception:  # pragma: no cover
            page = None
    try:
        view.hide()
    except Exception:  # pragma: no cover
        pass
    if bridge is not None:
        for name in ("opsEmitted", "opsJson", "replayFinished",
                     "pageFocusReleased", "pageKeyPressed", "pageZoomRefused",
                     "pageDrawingCommitted", "pageAlarmCreated",
                     "pageAlarmMoved"):
            signal = getattr(bridge, name, None)
            if signal is None:
                continue
            try:
                signal.disconnect()
            except (TypeError, RuntimeError):
                pass
    try:
        view.deleteLater()
    except Exception:  # pragma: no cover
        pass
    if page is not None:
        try:
            page.deleteLater()
        except Exception:  # pragma: no cover
            pass
    if host is not None:
        try:
            host.deleteLater()
        except Exception:  # pragma: no cover
            pass
    _drain(app)


@pytest.fixture()
def app():
    if APP is None:  # pragma: no cover
        pytest.skip("no QApplication — QtWebEngine is unavailable here")
    if not APP.arguments():
        pytest.skip(
            "the session QApplication was created with an empty argv; Chromium "
            "aborts on the first profile, so the page probes cannot run"
        )
    return APP


@pytest.fixture()
def make_view(app):
    views = []

    def _make():
        view = LV.LwcChartView()
        views.append(view)
        return view

    yield _make
    for view in reversed(views):
        _teardown_view(app, view)


def _d124_bars(n: int = 80) -> list:
    """Deterministic 5-minute bars priced to the page's 0.01 tick."""
    rows = []
    for i in range(n):
        base = 100.0 + (i % 10) * 0.5
        close = base + (0.4 if i % 2 == 0 else -0.3)
        rows.append(Bar(
            "D124", "5 mins", 1_700_000_000 + i * 300, base,
            max(base, close) + 0.25, min(base, close) - 0.25, close,
            1000.0 + i,
        ))
    return rows


def _boot_pinned_page(app, make_view, bars=None):
    """Load a real page and return ``(view, host)`` with bars on it."""
    view = make_view()
    view.resize(950, 850)
    _layout_page(view)
    host = view.ensure_host()
    _wait_until(
        app, lambda: getattr(view.bridge, "is_ready", False), 30_000,
        "the page to subscribe and call bridge.pageReady()", host=host,
    )
    view.set_timeframe("5 mins")
    view.update_chart(_d124_bars() if bars is None else bars)
    expected = len(view.plotted_bars)
    assert expected > 0
    _wait_until(
        app,
        lambda: _run_js(host, "window.lwSnapshot().candles.length") == expected,
        20_000, "the bars to reach the real page", host=host,
    )
    # The page's default price format is 0.01; assert the fixture explicitly
    # so the one-tick bound is the page's own minMove.
    _run_js(
        host,
        "window.lwHandles().candles.applyOptions({priceFormat: "
        "{type: 'price', precision: 2, minMove: 0.01}}); true",
    )
    return view, host


def _probe(host):
    return _run_js(host, "window.lwPriceProbe()")


def _enter_zoom(host):
    result = _run_js(
        host,
        "window.lwApplyChannel('interaction', {v: 1, ops: "
        "[{op: 'router_mode', mode: 'ZOOMING'}]})",
    )
    assert isinstance(result, dict) and result.get("error") is None


def _drag(host, x1: int, y1: int, x2: int, y2: int):
    js = """
(function () {
  var el = document.getElementById("chart");
  function fire(type, x, y, buttons) {
    el.dispatchEvent(new PointerEvent(type, {
      clientX: x, clientY: y, button: 0, buttons: buttons,
      pointerId: 77, pointerType: "mouse", isPrimary: true,
      bubbles: true, cancelable: true,
    }));
  }
  fire("pointerdown", %d, %d, 1);
  fire("pointermove", %d, %d, 1);
  fire("pointerup", %d, %d, 0);
  return {selection: window.lwZoomProbe().selection,
          pin: window.lwPriceProbe().pin};
})()
""" % (x1, y1, x2, y2, x2, y2)
    return _run_js(host, js)


def _wait_for_pin(app, host):
    _wait_until(
        app, lambda: (_probe(host) or {}).get("pin") is not None, 5_000,
        "the magnifier drag to pin the right price axis", host=host,
    )


# ── AC-D124.1 / AC-D124.2: the pin lands on the rendered axis ───────────────


@pytest.mark.webengine
@needs_webengine
def test_d124_magnifier_pin_lands_on_the_rendered_axis(app, make_view):
    """A real drag release pins; the rendered span equals the pin in ticks."""
    _view, host = _boot_pinned_page(app, make_view)
    before = _run_js(host, "window.lwVisibleRange().range")
    _enter_zoom(host)
    _drag(host, 200, 120, 420, 300)
    _wait_for_pin(app, host)
    # The viewport write and the scale's autoscale run on the page's next
    # frame; wait for the observable rather than racing it.
    _wait_until(
        app,
        lambda: _run_js(host, "window.lwVisibleRange().range") != before,
        5_000, "the selection to set the time range", host=host,
    )
    _pump(app, 100)

    probe = _probe(host)
    pane = _run_js(
        host, "window.lwHandles().chart.panes()[0].getHeight()")
    after = _run_js(host, "window.lwVisibleRange().range")

    pin = probe["pin"]
    tick = probe["tick"]
    assert tick == pytest.approx(0.01), (
        f"the fixture's tick is the page's priceFormat.minMove, got {tick!r}")
    assert after is not None and after != before, (
        "the selection must also set the time range")
    assert probe["autoScale"] is True, "the pin keeps autoscale armed"
    assert probe["scaleMargins"] == {"top": 0, "bottom": 0}, (
        "the pane margins are zeroed while pinned")
    assert probe["provider"] == {
        "priceRange": {"minValue": pin["min"], "maxValue": pin["max"]},
    }, "the installed provider returns exactly the pinned range"
    assert probe["paneHeight"] == pane, (
        "the probe reads chart.panes()[0].getHeight(), not clientHeight")
    assert abs(probe["rendered"]["max"] - pin["max"]) <= tick, (
        "the rendered axis top is the pin within one tick")
    assert abs(probe["rendered"]["min"] - pin["min"]) <= tick, (
        "the rendered axis bottom is the pin within one tick")


# ── AC-D124.3: a price-pane study cannot widen the pin ─────────────────────


@pytest.mark.webengine
@needs_webengine
def test_d124_bollinger_study_cannot_widen_the_pinned_range(app, make_view):
    """Bollinger values far outside the pin leave the rendered span unchanged."""
    _view, host = _boot_pinned_page(app, make_view)
    _enter_zoom(host)
    _drag(host, 200, 120, 420, 300)
    _wait_for_pin(app, host)
    _pump(app, 100)
    before = _probe(host)

    result = _run_js(host, """
(function () {
  var ts = window.lwSnapshot().candles.slice(0, 8).map(function (r) {
    return r.time;
  });
  var value = ts.map(function (_, i) { return 900 + i; });
  return window.lwApplyChannel("studies", {v: 1, ops: [{
    op: "set_study", series: "studies", kind: "bollinger:0",
    pane: "price", style: {color: "#f87171"},
    cols: {ts: ts, value: value},
  }]});
})()
""")
    assert isinstance(result, dict) and result.get("error") is None, result
    _pump(app, 250)

    after = _probe(host)
    tick = after["tick"]
    # The study's values are ~900 while the pin is near 100: an unguarded
    # study series would drag the autoscaled axis out to ~907.
    assert abs(after["rendered"]["max"] - after["pin"]["max"]) <= tick
    assert abs(after["rendered"]["min"] - after["pin"]["min"]) <= tick
    assert abs(after["rendered"]["max"] - before["rendered"]["max"]) <= tick
    assert abs(after["rendered"]["min"] - before["rendered"]["min"]) <= tick
    assert after["provider"] == before["provider"], (
        "the study series carries the same provider, so the pin is unchanged")


# ── AC-D124.4: the second pin keeps the saved pair; Reset restores it ──────


@pytest.mark.webengine
@needs_webengine
def test_d124_second_pin_does_not_overwrite_saved_margins(app, make_view):
    """Pin, pin again without a clear, then Reset: {top:.2, bottom:.1} returns."""
    _view, host = _boot_pinned_page(app, make_view)
    _run_js(host, """
(function () {
  window.__p33Errors = [];
  window.addEventListener("error", function (ev) {
    window.__p33Errors.push(String(
      (ev && (ev.message || ev.error)) || ev));
  });
  var origError = console.error;
  console.error = function () {
    window.__p33Errors.push(Array.prototype.join.call(arguments, " "));
    return origError.apply(console, arguments);
  };
  return true;
})()
""")
    _enter_zoom(host)
    _drag(host, 200, 120, 420, 300)
    _wait_for_pin(app, host)
    first = _probe(host)
    assert first["scaleMargins"] == {"top": 0, "bottom": 0}

    # A second pin without a clear: the live margins are {0, 0}, so saving
    # them again would lose the real pair.
    _drag(host, 180, 100, 440, 280)
    _pump(app, 150)
    second = _probe(host)
    assert second["pin"] is not None
    assert second["pin"] != first["pin"], "the second drag re-pins"
    assert second["scaleMargins"] == {"top": 0, "bottom": 0}

    _run_js(host, "document.getElementById('control-reset').click(); true")
    _wait_until(
        app, lambda: (_probe(host) or {}).get("pin") is None, 5_000,
        "Reset to drop the pin", host=host,
    )
    after = _probe(host)
    assert after["scaleMargins"] == {"top": 0.2, "bottom": 0.1}, (
        "Reset restores the pair saved on the first pin, not the zeroed live one")
    assert after["autoScale"] is True, "base autoscale is restored"
    assert after["provider"] is None, (
        "without a pin the provider hands the axis back to base autoscale")

    errors = _run_js(host, "window.__p33Errors || []")
    bad = [e for e in (errors or [])
           if "autoscaleInfoProvider is not a function" in str(e)]
    assert not bad, f"the provider-type error was logged: {bad!r}"


EASTERN = ZoneInfo("America/New_York")


def _et_ts(hour, minute=0, day=10, month=1, year=2024):
    """Epoch seconds for an ET wall-clock instant through ``ZoneInfo``."""
    return int(datetime(year, month, day, hour, minute,
                        tzinfo=EASTERN).timestamp())


def _bar(ts, timeframe="5 mins"):
    return Bar(symbol="TEST", timeframe=timeframe, ts=ts, open=100, high=101,
               low=99, close=100, volume=1000)


def _span(start_ts, end_ts, step_minutes=5, timeframe="5 mins"):
    """Continuous bars from ``start_ts`` through ``end_ts`` inclusive."""
    step = step_minutes * 60
    return [_bar(ts, timeframe) for ts in range(start_ts, end_ts + step, step)]


def _overnight(regions):
    return [row for row in regions if row["kind"] == "overnight"]


# ── AC-D129.2: the newest bar's own span produces a band ───────────────────


def test_d129_two_bar_session_shades_the_20_00_span():
    """16:00 + 20:00 shades the 20:00 bar on the load's **real** axis.

    ``LwcChartView`` passes the load as both ``bars`` and ``plotted``; the
    logical indices advance by ``round(dx / period)``, so the two bars four
    hours apart sit at indices ``[0, 48]`` and the 20:00 bar's own span ends
    at ``indices[-1] + 0.5 == 48.5``. A bar-count clamp (``n - 0.5 == 1.5``)
    would truncate the post band and drop the overnight band entirely.
    """
    bars = [_bar(_et_ts(16, 0)), _bar(_et_ts(20, 0))]
    service = [band for band in SS.session_bands(bars, "5 mins")
               if band["kind"] == "overnight"]
    assert service == [{
        "kind": "overnight",
        "start_ts": _et_ts(20, 0),
        "end_ts": _et_ts(20, 0) + 300,
    }]

    _xs, indices, _cmap = LV.drawing_axis(bars, "5 mins", True)
    assert indices == [0, 48]
    regions = LV.session_regions(bars, bars, "5 mins", True)
    post = [row for row in regions if row["kind"] == "post"]
    overnight = _overnight(regions)
    assert len(post) == 1 and len(overnight) == 1
    assert (post[0]["from"], post[0]["to"]) == (0.0, 48.0)
    assert (overnight[0]["from"], overnight[0]["to"]) == (48.0, 48.5)
    assert all(0 <= row["from"] < row["to"] <= indices[-1] + 0.5
               for row in regions)

    # A lone 21:00 bar's service band is exactly [21:00, 21:05); on its real
    # one-row axis both edges map to index 0, so the retained ``end <= start``
    # drop draws nothing (AC-D129.3).
    single = [_bar(_et_ts(21, 0))]
    assert SS.session_bands(single, "5 mins") == [{
        "kind": "overnight",
        "start_ts": _et_ts(21, 0),
        "end_ts": _et_ts(21, 0) + 300,
    }]
    assert LV.session_regions(single, single, "5 mins", True) == []


def test_d129_mid_session_hole_keeps_the_final_band():
    """A within-session hole must not truncate or drop the newest bar's band.

    The lunch hole (12:00 -> 13:00 on 5 mins) is inside the 04:00-20:00 ETH
    window, so ``D21.4.4`` keeps 12 whitespace slots: the newest 20:00 bar
    sits at ``indices[-1] == 126`` with only 116 bars. A bar-count clamp
    (``115.5``) truncated the post band at 115.5 and dropped the overnight
    band; the logical-index clamp keeps both on the newest bar's own span.
    """
    bars = (_span(_et_ts(9, 30), _et_ts(12, 0))
            + _span(_et_ts(13, 0), _et_ts(20, 0)))
    _xs, indices, _cmap = LV.drawing_axis(bars, "5 mins", True)
    assert indices[-1] == 126
    assert indices[-1] > len(bars) - 1

    regions = LV.session_regions(bars, bars, "5 mins", True)
    post = [row for row in regions if row["kind"] == "post"]
    overnight = _overnight(regions)
    assert len(post) == 1 and len(overnight) == 1
    assert (post[0]["from"], post[0]["to"]) == (78.0, 126.0)
    assert (overnight[0]["from"], overnight[0]["to"]) == (126.0, 126.5)
    assert all(0 <= row["from"] < row["to"] <= indices[-1] + 0.5
               for row in regions)


# ── AC-D129.3: the zero-width case is unchanged ────────────────────────────


def test_d129_zero_width_window_emits_nothing_and_nothing_extrapolates():
    """RTH ending 15:55 leaves the 16:00 post window zero width; the coverage
    gate and the retained ``end <= start`` drop still draw nothing, and no
    band reaches past ``n - 0.5``."""
    rth = _span(_et_ts(9, 30), _et_ts(15, 55))
    # The newest bar's own END is exactly the post window's 16:00 start.
    assert SS.session_bands(rth, "5 mins") == []
    assert LV.session_regions(rth, rth, "5 mins", True) == []

    # A lone plotted bar has no fractional span (both edges map to its single
    # index), so the retained ``end <= start`` drop applies and the amended
    # service band is never extrapolated.
    single = [_bar(_et_ts(21, 0))]
    assert SS.session_bands(single, "5 mins")[0]["end_ts"] == \
        _et_ts(21, 0) + 300
    assert LV.session_regions(single, single, "5 mins", True) == []

    # The amended band never reaches past the newest bar's right edge.
    bars = _span(_et_ts(4, 0), _et_ts(20, 0))
    regions = LV.session_regions(bars, bars, "5 mins", True)
    assert regions
    assert all(0 <= row["from"] < row["to"] <= len(bars) - 0.5
               for row in regions)


# ── AC-D129.5: the record carries the amendment in place ───────────────────


def test_d129_amendment_is_recorded_in_place():
    """Presence assertions over ``requirements.md`` (read-only for this task)."""
    text = REQUIREMENTS.read_text(encoding="utf-8")

    # D110.3 — the in-place amendment paragraph.
    assert "[AMENDED 2026-12-11 — P33/D129]" in text
    assert ("The clip end is `t_max + bar_period`, not `t_max`, for all "
            "three kinds") in text
    # AC-D110.3 — the amended `to` clause.
    assert "**amended 2026-12-11 by P33/D129**" in text
    # The P32 Constraints' freeze line.
    assert ("The **load-edge clip** is the one authorised exception, amended "
            "by P33/D129 (`t_max + bar_period`)") in text
    # AC-D110.6's scope parenthetical names it.
    assert "**not** the load-edge clip amended by P33/D129" in text
    # FI-P32-1's text stands, superseded only for the clip point.
    assert ("`FI-P32-1` stands for that case and is superseded only for the "
            "clip point") in text
    assert ("This is the reading `FI-P32-1` recorded, and it stands "
            "**except** for the clip point (A282).") in text


# ── D114: every real symbol switch publishes exactly one intent ────────────


def _unit_view() -> LV.LwcChartView:
    """A page-less view (no host): its interaction log is the emitted ops."""
    _ensure_app()
    return LV.LwcChartView()


def _d114_bars(symbol: str, base: float = 100.0, n: int = 60) -> list:
    rows = []
    for i in range(n):
        price = base + (i % 5) * 0.5
        rows.append(Bar(
            symbol, "5 mins", 1_700_000_000 + i * 300, price,
            price + 0.5, price - 0.5, price, 1000.0 + i,
        ))
    return rows


def _symbol_change_ops(view, start: int) -> list:
    return [op for op in view.interaction_ops[start:]
            if op.get("intent") == "symbol_change"]


def test_d114_idle_switch_publishes_exactly_one_symbol_change():
    """AC-D114.1: an ``IDLE`` switch still emits the new-symbol intent."""
    view = _unit_view()
    view.set_symbol("AAA")
    assert view.router.active_mode.name == "IDLE"
    before = len(view.interaction_ops)

    view.set_symbol("BBB")

    ops = _symbol_change_ops(view, before)
    assert len(ops) == 1
    assert ops[0] == {"op": "router_mode", "mode": "IDLE",
                      "intent": "symbol_change", "refused": False}


def test_d114_same_symbol_reload_publishes_no_symbol_change():
    """AC-D114.3: a timeframe change/reload of the same symbol is not a switch."""
    view = _unit_view()
    view.set_symbol("AAA")
    view.update_chart(_d114_bars("AAA"))
    before = len(view.interaction_ops)

    view.set_symbol("AAA")
    view.set_timeframe("15 mins")
    view.update_chart(_d114_bars("AAA"))

    assert view.interaction_ops[before:] == []


def test_d114_mid_gesture_switch_publishes_one_and_returns_idle():
    """AC-D114.4: exactly one op, not one from the reset and one from the
    switch, and the router is ``IDLE`` afterwards."""
    view = _unit_view()
    view.set_symbol("AAA")
    view.set_drawing_tool("trendline")
    assert view.router.active_mode.name == "DRAWING"
    before = len(view.interaction_ops)

    view.set_symbol("BBB")

    assert len(_symbol_change_ops(view, before)) == 1
    assert view.router.active_mode.name == "IDLE"


@pytest.mark.webengine
@needs_webengine
def test_d114_idle_switch_rearms_the_page_for_the_next_candles_set(
        app, make_view):
    """AC-D114.2: the intent arms the page's one-shot flag; the new symbol's
    first replace consumes it (pin cleared), cancels the drag, arms autoscale
    and fits the new series."""
    view = make_view()
    view.resize(950, 850)
    _layout_page(view)
    host = view.ensure_host()
    _wait_until(
        app, lambda: getattr(view.bridge, "is_ready", False), 30_000,
        "the page to subscribe and call bridge.pageReady()", host=host,
    )
    view.set_timeframe("5 mins")
    view.set_symbol("AAA")
    view.update_chart(_d114_bars("AAA", base=100.0, n=60))
    count_aaa = len(view.plotted_bars)
    assert count_aaa > 0
    _wait_until(
        app,
        lambda: _run_js(host, "window.lwSnapshot().candles.length") == count_aaa,
        20_000, "the AAA bars to reach the real page", host=host,
    )
    before = _run_js(host, "window.lwVisibleRange()")

    # The switch happens from IDLE (the D114 defect case): the emitted intent
    # arms ``pendingSymbolChange`` on the page.
    view.set_symbol("BBB")
    _pump(app, 150)

    # Put a page-owned pin on the still-loaded AAA series AFTER the intent. A
    # replace can clear it only if the intent armed the one-shot flag.
    pinned = _run_js(
        host, "window.lwPricePinProbe({min: 90, max: 110}).pin")
    assert pinned is not None

    _enter_zoom(host)
    drag = _run_js(host, """
(function () {
  var el = document.getElementById("chart");
  function fire(type, x, y, buttons) {
    el.dispatchEvent(new PointerEvent(type, {
      clientX: x, clientY: y, button: 0, buttons: buttons,
      pointerId: 91, pointerType: "mouse", isPrimary: true,
      bubbles: true, cancelable: true,
    }));
  }
  fire("pointerdown", 200, 120, 1);
  fire("pointermove", 420, 300, 1);
  return window.lwZoomProbe().selection;
})()
""")
    assert drag is not None, "the magnifier drag is in flight before the replace"

    view.update_chart(_d114_bars("BBB", base=220.0, n=40))
    count_bbb = len(view.plotted_bars)
    assert count_bbb > 0
    _wait_until(
        app,
        lambda: _run_js(host, "window.lwSnapshot().candles.length") == count_bbb,
        20_000, "the BBB bars to replace the series", host=host,
    )
    _wait_until(
        app, lambda: _run_js(host, "window.lwZoomProbe().selection") is None,
        5_000, "the new-symbol replace to cancel the drag", host=host,
    )
    _pump(app, 100)

    probe = _probe(host)
    assert probe["pin"] is None, (
        "the replace consumed pendingSymbolChange and dropped the AAA pin")
    assert probe["autoScale"] is True, "price autoscale is armed for the new symbol"

    after = _run_js(host, "window.lwVisibleRange()")
    assert after["newestSlot"] == count_bbb - 1
    assert after["range"] != before["range"], "the viewport fitted the new series"
    assert after["range"]["from"] <= 0
    assert after["range"]["to"] >= count_bbb - 1

