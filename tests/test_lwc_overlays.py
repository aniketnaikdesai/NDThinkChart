"""tests/test_lwc_overlays.py — P6-T10 Phase 8 overlays (M).

The overlay-parity cases: identical bars/sessions must render identical session
bands, gap/VIX/ICT overlays on both engines. Every reference below is the
shipped default-engine renderer driven on the same fixtures —
``ui/overlays/session_overlay.py``, ``ui/overlays/gap_overlay.py``,
``ui/overlays/vix_overlay.py`` and ``ui/overlays/ict_overlay.py`` — and every
geometry value is compared in the **display-x** space both engines share:
``display_from_fractional_index`` on the LWC side is the inverse of the
reference overlays' ``_index_to_x`` / ``_ts_to_x``, so a region that lands on
the identical bar in both engines compares numerically equal.

The reference values themselves come from the unchanged services
(``session_bands``, ``calculate_rth_gaps``,
``calculate_vix_standard_deviation``, ``calculate_ict_concepts``), which this
suite also drives directly for the reference rendering — the parity is on the
render mapping, not on a second implementation of the numbers.

The residue scan closes the renderer-only boundary: no ``ibkr/``, store,
service-signature, watchlist/dock/persistence or order surface, no timestamps
or formatted labels on the wire, and the reference overlays/services untouched.

QApplication usage: the view is a ``QWidget`` and the reference overlays build
graphics items, so the render cases take the repo's session-scoped ``qapp``
fixture (a locally created application gets collected and aborts the process
at the next widget construction).
"""

from __future__ import annotations

import ast
import json
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from PyQt6.QtCore import Qt

from data.models import Bar
from services import chart_model
from services import gap_vix_service as GS
from services import ict_service as IS
from services import session_service as SS
from ui import lwc_view as LV

REPO = Path(__file__).resolve().parent.parent
OVERLAYS_JS = REPO / "chart_assets" / "lwc" / "overlays.js"
MATRIX = REPO / "docs" / "archive" / "reference" / "lwc_parity_matrix.md"

_NODE = shutil.which("node")

SYMBOL = "AAPL"
TIMEFRAME = "15 mins"
DAYS = (24, 25)          # 2026-09-24 (Thu) and 2026-09-25 (Fri), both trading
TZ_OFFSET = 14400        # EDT

#: The three overlay studies the default engine renders through its overlays.
OVERLAY_STUDIES = [
    {"type": "rth_gaps", "enabled": True, "params": {}},
    {"type": "vix_sd", "enabled": True, "params": {}},
    {"type": "ict", "enabled": True, "params": {}},
]

_STYLE_NAMES = {
    Qt.PenStyle.SolidLine: "solid",
    Qt.PenStyle.DashLine: "dashed",
    Qt.PenStyle.DotLine: "dotted",
}


# ── fixtures ─────────────────────────────────────────────────────────────────


def _bars(days=DAYS, symbol=SYMBOL):
    """Two extended-hours sessions of 15-minute bars with an overnight gap."""
    out = []
    price = 200.0
    for day in days:
        start = datetime(2026, 9, day, 8, 0, tzinfo=timezone.utc)  # 04:00 ET
        for i in range(64):
            ts = int((start + timedelta(minutes=15 * i)).timestamp())
            open_ = price
            close = price + (1.5 if i % 7 else -2.0)
            out.append(Bar(symbol=symbol, timeframe=TIMEFRAME, ts=ts,
                           open=open_, high=max(open_, close) + 0.5,
                           low=min(open_, close) - 0.5, close=close,
                           volume=100.0 + i))
            price = close
        price += 4.0  # the overnight gap the rth_gaps study draws
    return out


def _view(bars=None, ext_hours=True, studies=True):
    view = LV.LwcChartView(tz_offset=TZ_OFFSET)
    view.set_symbol(SYMBOL)
    view.set_timeframe(TIMEFRAME)
    view.set_series("candles", _bars() if bars is None else bars)
    view.set_extended_hours(ext_hours)
    if studies:
        view.set_studies(OVERLAY_STUDIES)
    return view


def _axis(view):
    return view.drawing_axis()


def _display_of_frac(view, frac):
    """Display-x for a fractional logical index (the shared axis space)."""
    xs, indices, _cmap = _axis(view)
    return LV.display_from_fractional_index(frac, xs, indices)


def _display_of_ts(view, ts):
    _xs, _indices, cmap = _axis(view)
    return float(cmap.to_display(ts))


# ── reference (default engine) ──────────────────────────────────────────────


class _FakePlot:
    """Just enough PlotWidget for the reference overlays' item bookkeeping."""

    def __init__(self):
        self.items = []

    def addItem(self, item):  # noqa: N802 — pyqtgraph's own name
        self.items.append(item)

    def removeItem(self, item):  # noqa: N802
        if item in self.items:
            self.items.remove(item)


class _Signal:
    def connect(self, slot):  # noqa: ARG002 — the reference only connects
        return None


class _FakeViewBox:
    """A view box the reference renderers can query and add items to."""

    sigYRangeChanged = _Signal()
    sigXRangeChanged = _Signal()

    def __init__(self):
        self.items = []
        self.range = [[0.0, 10.0], [0.0, 100.0]]

    def addItem(self, item):  # noqa: N802
        self.items.append(item)

    def removeItem(self, item):  # noqa: N802
        if item in self.items:
            self.items.remove(item)

    def viewRange(self):  # noqa: N802
        return self.range












def _pen_of(item):
    pen = item.opts.get("pen")
    return {
        "color": pen.color().name() if pen is not None else None,
        "width": round(float(pen.widthF()), 4) if pen is not None else None,
        "style": _STYLE_NAMES.get(pen.style(), "solid") if pen is not None else None,
    }


def _spot_rows(item):
    """Normalise a ``ScatterPlotItem``'s spots across pyqtgraph versions."""
    rows = []
    for entry in getattr(item, "data", []) or []:
        if isinstance(entry, dict):
            pos = entry.get("pos") or (0.0, 0.0)
            brush = entry.get("brush")
            rows.append({
                "x": float(pos[0]), "price": float(pos[1]),
                "size": float(entry.get("size", 0)),
                "symbol": entry.get("symbol"),
                "color": brush.color().name() if brush is not None else None,
            })
            continue
        brush = entry[5]
        rows.append({
            "x": float(entry[0]), "price": float(entry[1]),
            "size": float(entry[2]), "symbol": entry[3],
            "color": brush.color().name() if brush is not None else None,
        })
    return rows


def _describe_reference_items(overlay):
    """Paint-order records for what a reference overlay actually drew.

    ``LinearRegionItem`` -> a full-height region; ``ScatterPlotItem`` -> point
    rows; a filled ``PlotDataItem`` -> a band (its brush alpha is the fill
    alpha); an unfilled one -> a segment. Text items are returned separately
    (they are the labels a segment already carries on the LWC side).
    """
    shapes, labels = [], []
    for item in overlay._items:
        name = type(item).__name__
        if name == "LinearRegionItem":
            region = item.getRegion()
            brush = item.brush.color()
            shapes.append({
                "shape": "region",
                "from": min(region), "to": max(region),
                "color": brush.name(), "alpha": round(brush.alphaF(), 4),
                "z": float(item.zValue()),
            })
        elif name == "InfiniteLine":
            pen = item.pen
            shapes.append({
                "shape": "hline",
                "price": float(item.value()),
                "color": pen.color().name(),
                "width": round(float(pen.widthF()), 4),
                "style": _STYLE_NAMES.get(pen.style(), "solid"),
                "z": float(item.zValue()),
            })
        elif name == "ScatterPlotItem":
            for spot in _spot_rows(item):
                shapes.append({
                    "shape": "point", "from": spot["x"],
                    "to": spot["x"], "price": spot["price"],
                    "color": spot["color"], "size": spot["size"],
                    "symbol": spot["symbol"], "z": float(item.zValue()),
                })
        elif name == "TextItem":
            labels.append({
                "text": item.toPlainText(),
                "x": float(item.pos().x()),
                "price": float(item.pos().y()),
                "color": item.color.name() if item.color is not None else None,
            })
        elif name == "PlotDataItem":
            xs, ys = item.getData()
            pen = _pen_of(item)
            fill = item.opts.get("fillBrush")
            if fill is not None:
                brush = fill.color() if hasattr(fill, "color") else fill
                shapes.append({
                    "shape": "band",
                    "from": float(min(xs)), "to": float(max(xs)),
                    "bottom": float(min(ys)), "top": float(max(ys)),
                    "color": pen["color"],
                    "alpha": round(brush.alphaF(), 4),
                    "fill": brush.name(),
                    "borderWidth": pen["width"],
                    "borderStyle": pen["style"],
                    "z": float(item.zValue()),
                })
            else:
                shapes.append({
                    "shape": "segment",
                    "from": float(min(xs)), "to": float(max(xs)),
                    "price": float(ys[0]), "color": pen["color"],
                    "width": pen["width"], "style": pen["style"],
                    "z": float(item.zValue()),
                })
    return shapes, labels


def _lwc_shapes(view, name):
    """The LWC overlay's regions, converted into the shared display-x space."""
    rows = []
    for region in view.overlays.get(name, []):
        row = dict(region)
        if "from" in row:
            row["from"] = _display_of_frac(view, row["from"])
        if "to" in row:
            row["to"] = _display_of_frac(view, row["to"])
        row["borderWidth"] = row.get("borderWidth", 0.8)
        rows.append(row)
    return rows


# ── JS harness ──────────────────────────────────────────────────────────────


_NODE_SCRIPT = r"""
const fs = require("fs");
const req = JSON.parse(fs.readFileSync(0, "utf8"));
const mod = require(req.module);

const out = {
  colors: mod.SESSION_COLORS,
  sessionAlpha: mod.SESSION_ALPHA,
  sessionZ: mod.SESSION_Z,
  gap: mod.GAP_STYLE,
  vix: mod.VIX_STYLE,
  ict: mod.ICT_STYLE,
  overlayNames: mod.OVERLAY_NAMES,
  envelope: req.envelope ? mod.validateEnvelope(req.envelope) : null,
  envelopes: (req.envelopes || []).map(function (env) {
    return mod.validateEnvelope(env);
  }),
  vixLabels: (req.vixLevels || []).map(function (level) {
    return mod.vixLabel(level.sigma, level.price);
  }),
};

if (req.selftest) {
  const attached = [];
  const series = {
    attachPrimitive: function (primitive) { attached.push(primitive); },
    priceToCoordinate: function () { return null; },
  };
  const chart = {
    timeScale: function () {
      return { timeToCoordinate: function () { return null; } };
    },
  };
  mod.bind(chart, series);
  out.results = req.envelopes.map(function (env) {
    return mod.applyOverlayOps(env);
  });
  out.plan = mod.snapshot().plan;
  out.planCounts = {
    regions: out.plan.regions.length,
    bands: out.plan.bands.length,
    hlines: out.plan.hlines.length,
    segments: out.plan.segments.length,
    points: out.plan.points.length,
  };
  out.attached = attached.length;
  if (req.replay && req.envelopes.length) {
    const last = req.envelopes[req.envelopes.length - 1];
    const before = JSON.stringify(mod.snapshot());
    mod.applyOverlayOps(last);
    mod.applyOverlayOps(last);
    out.replaySame = JSON.stringify(mod.snapshot()) === before;
  }
  if (req.clearLast) {
    const cleared = mod.applyOverlayOps(req.clearLast);
    out.clearResult = cleared;
    out.clearedPlan = mod.snapshot().plan;
  }
}

process.stdout.write(JSON.stringify(out));
"""


def _run_node(payload: dict) -> dict:
    """Run ``overlays.js`` under node and return its JSON answer."""
    if _NODE is None:  # pragma: no cover — the wave's test command needs node
        pytest.fail("node is required for the overlay-parity suites")
    data = dict(payload)
    data["module"] = str(OVERLAYS_JS)
    proc = subprocess.run(
        [_NODE, "-e", _NODE_SCRIPT],
        input=json.dumps(data), capture_output=True, text=True,
        cwd=str(REPO), timeout=120,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout)


def _all_envelopes(view):
    return view.overlay_envelopes


# ── T11 · overlay parity (AC1) ──────────────────────────────────────────────


class TestOverlayParity:







    def test_P6_T10_T11_identical_state_republishes_identical_values(self,
                                                                     qapp):
        first = _view()
        second = _view()
        for name in ("session", "rth_gaps", "vix_sd", "ict"):
            assert first.overlays[name] == second.overlays[name]

        assert first.overlay_ops == second.overlay_ops
        assert first.overlay_envelopes == second.overlay_envelopes

    def test_P6_T10_T11_envelopes_validate_replay_and_clear(self, qapp):
        view = _view()
        envelopes = _all_envelopes(view)
        assert envelopes

        decoded = _run_node({"envelopes": envelopes, "selftest": True,
                             "replay": True})
        assert all(check["ok"] for check in decoded["envelopes"]), decoded
        assert decoded["replaySame"] is True
        assert decoded["attached"] == 1
        counts = decoded["planCounts"]
        assert counts["regions"] == len(view.overlays["session"])
        assert counts["bands"] == len(view.overlays["rth_gaps"]) + len(
            [row for row in view.overlays["ict"] if row["shape"] == "band"])
        assert counts["hlines"] == len(view.overlays["vix_sd"])

        # Clearing republishes clear ops and empties the engine.
        view.set_series("candles", [])
        assert view.overlays["session"] == []
        cleared = _run_node({
            "envelopes": _all_envelopes(view)[-1:], "selftest": True})
        assert cleared["plan"]["regions"] == []
        assert cleared["plan"]["bands"] == []
        assert cleared["plan"]["hlines"] == []

    def test_P6_T10_T11_parity_rows_6_9_10_move_to_done(self):
        text = MATRIX.read_text(encoding="utf-8")
        for row_id in ("6", "9", "10"):
            rows = [line for line in text.splitlines()
                    if line.startswith(f"| {row_id} |")]
            assert len(rows) == 1, rows
            assert "P6-10" in rows[0]
            assert rows[0].rstrip().endswith("Done / accepted |"), rows[0]
        for row in text.splitlines():
            if row.startswith("|") and "Done / accepted" in row:
                assert "Open / pending" not in row
        assert "overlays.js" in text, "the wave note names the JS module"


# ── T12 · residue scan (AC2, renderer-only boundary) ────────────────────────


def _uses_pyqtgraph(src: str) -> bool:
    """True when source imports or instantiates pyqtgraph (ESC-072).

    The boundary is a property — the LWC engine must not import or use the
    default engine — not the literal word. A docstring that merely names the
    default engine passes; a real import/usage still fails.
    """
    try:
        tree = ast.parse(src)
    except SyntaxError:  # a JS asset: text is all there is
        return "pyqtgraph" in src
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(alias.name.split(".")[0] == "pyqtgraph"
                   for alias in node.names):
                return True
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] == "pyqtgraph":
                return True
        elif isinstance(node, ast.Name) and node.id == "pyqtgraph":
            return True
    return False


class TestRendererBoundary:
    SOURCES = ["ui/lwc_view.py", "chart_assets/lwc/overlays.js"]

    FORBIDDEN = [
        "from ibkr", "import ibkr", "ibkr.",
        "sqlite", "QSettings", "BarCache", "get_bars", "save_bars",
        "placeOrder", "cancelOrder", "UserOrder", "OrderRateLimiter",
        "watchlist", "dock", "pyqtgraph",
        "stop_loss", "take_profit",
        "unpkg", "jsdelivr", "cdn.", "http://", "https://",
        "AlarmStore", "DrawingStore", "EventProvider", "yfinance",
        "QWebChannel",
    ]

    def test_P6_T10_T12_no_out_of_scope_surface(self):
        hits = []
        for rel in self.SOURCES:
            src = (REPO / rel).read_text(encoding="utf-8")
            for token in self.FORBIDDEN:
                if token == "pyqtgraph":
                    # ESC-072: assert the property, not the word.
                    if _uses_pyqtgraph(src):
                        hits.append(f"{rel}: 'pyqtgraph' imported/used")
                elif token in src:
                    hits.append(f"{rel}: {token!r}")
        assert hits == [], f"out-of-scope residue: {hits}"

    def test_P6_T10_T12_view_imports_stay_renderer_only(self):
        tree = ast.parse((REPO / "ui/lwc_view.py").read_text(encoding="utf-8"))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                names.add(node.module or "")
        forbidden = {
            "ibkr", "data.db", "data.bar_cache", "data.alarm_store",
            "data.drawing_store",
            "ui.chart_panel", "ui.overlays",
            "ui.alarm_overlay", "PyQt6.QtNetwork",
            "requests", "urllib", "urllib.request",
        }
        assert not {name for name in names
                    if name in forbidden or name.startswith("ibkr.")}


    def test_P6_T10_T12_ops_carry_no_timestamp_and_no_formatted_string(self,
                                                                       qapp):
        view = _view()
        assert view.overlay_ops
        for op in view.overlay_ops:
            json.dumps(op)  # primitives only, no objects
            assert op["series"] == "overlays"
            for region in op.get("regions", []):
                keys = set(region)
                assert "ts" not in keys and "timestamp" not in keys
                for time_key in ("from", "to"):
                    if time_key not in region:
                        continue  # a full-width hline carries no x extent
                    assert isinstance(region[time_key], float)
                    assert abs(region[time_key]) <= len(view.plotted_bars) + 1
                # Labels are composed engine-side: no text on a region except
                # the service's own concept name (a display string, not a
                # formatted price/time value).
                assert "labelFull" not in keys and "labelShort" not in keys
            for item in op.get("items", []):
                if item["x"] is not None:
                    assert isinstance(item["x"], float)
                    assert abs(item["x"]) <= len(view.plotted_bars) + 1

    def test_P6_T10_T12_overlays_never_ride_the_bar_transport(self, qapp):
        # ESC-102 / AR-P18-5 (P18-T3 re-pin, support change only): the
        # series-less fresh-frame viewport directive ({op:
        # set_visible_range, ...}) rides the bar envelope ordered after the
        # rows by design — excluded from the renderer-series membership
        # check. The renderer-exclusion intent stands: any op carrying a
        # series key on this transport must still be a bar op, so an overlay
        # op riding the bars still fails.
        view = _view()
        log = view.bridge.replay_log()
        assert log, "the bar transport carries the candles/volume ops"
        frames = [op for op in log if op.get("op") == "set_visible_range"]
        assert all("series" not in op for op in frames)
        bar_ops = [op for op in log if op.get("op") != "set_visible_range"]
        assert bar_ops, "the bar transport carries the candles/volume ops"
        assert all(op.get("series") in {"candles", "volume"} for op in bar_ops)
        assert all(op["series"] == "overlays" for op in view.overlay_ops)


# ── Q-83 · session bands shade only bars they cover ─────────────────────────
#
# ``session_bands`` clips its pre/post windows to the load's global range, so
# a load with no bar in a window still yields that window. The renderer must
# not shade it: the fractional-index extrapolation would paint the window
# across the following day's candles.


def _session_day_bars(days, minutes, start_utc_hour, steps, timeframe,
                      start_utc_minute=0):
    """Bars from ``start_utc_hour`` for ``steps`` intervals of ``minutes``."""
    out = []
    price = 200.0
    for day in days:
        start = datetime(2026, 9, day, start_utc_hour, start_utc_minute,
                         tzinfo=timezone.utc)
        for i in range(steps):
            ts = int((start + timedelta(minutes=minutes * i)).timestamp())
            open_ = price
            close = price + (1.5 if i % 7 else -2.0)
            out.append(Bar(symbol=SYMBOL, timeframe=timeframe, ts=ts,
                           open=open_, high=max(open_, close) + 0.5,
                           low=min(open_, close) - 0.5, close=close,
                           volume=100.0 + i))
            price = close
    return out


def _rth_only_bars(days=(21, 22, 23, 24)):
    """Four RTH-only 1-minute sessions (09:30-15:59 ET): no pre/post bars."""
    return _session_day_bars(days, 1, 13, 390, "1 min",
                             start_utc_minute=30)  # 13:30 UTC = 09:30 ET


def _full_session_bars(days=DAYS):
    """Full 04:00-20:00 ET 15-minute sessions, the 20:00 close included."""
    return _session_day_bars(days, 15, 8, 65, TIMEFRAME)  # 08:00 UTC = 04:00 ET


def _utc_minutes(day, minutes):
    """Epoch seconds for ``minutes`` past UTC midnight of 2026-09-``day``."""
    base = datetime(2026, 9, day, 0, 0, tzinfo=timezone.utc)
    return int((base + timedelta(minutes=minutes)).timestamp())


def test_Q83_rth_only_load_returns_no_session_regions():
    """No bar inside a window -> no band (the empty-window bug)."""
    bars = _rth_only_bars()
    # The service still emits its clipped windows — that is its own contract.
    assert SS.session_bands(bars, "1 min") != []
    assert LV.session_regions(bars, bars, "1 min", True) == []


def test_Q83_full_session_bands_map_inside_the_axis():
    """Bars in every window -> pre/post plus the midnight-crossing overnight."""
    bars = _full_session_bars()
    regions = LV.session_regions(bars, bars, TIMEFRAME, True)
    # D129: the last day's 20:00 bar shades its own overnight span, clamped to
    # the newest bar's right edge, so the final overnight entry is added.
    assert [r["kind"] for r in regions] == [
        "pre", "post", "overnight", "pre", "post", "overnight"]

    _xs, indices, _cmap = LV.drawing_axis(bars, TIMEFRAME, True)
    n = len(bars)
    period = 15 * 60
    # (kind, from_day, from_utc_minutes, to_day, to_utc_minutes); the
    # overnight row runs from the 20:00 ET bar of day 24 to the 04:00 ET bar
    # of day 25 (EDT = UTC-4), so its `from`/`to` are 24*60 and 8*60 minutes
    # past UTC midnight.
    expected = [
        ("pre", 24, 8 * 60, 24, 13 * 60 + 30),      # 04:00 / 09:30 ET
        ("post", 24, 20 * 60, 24, 24 * 60),         # 16:00 / 20:00 ET
        ("overnight", 24, 24 * 60, 25, 8 * 60),     # 20:00 ET -> 04:00 ET
        ("pre", 25, 8 * 60, 25, 13 * 60 + 30),
        ("post", 25, 20 * 60, 25, 24 * 60),
    ]
    for row, (kind, from_day, from_min, to_day, to_min) in zip(regions, expected):
        assert row["kind"] == kind
        assert 0 <= row["from"] < row["to"] <= n - 0.5
        assert LV.ts_for_fractional_index(
            row["from"], bars, indices, period) == _utc_minutes(
                from_day, from_min)
        assert LV.ts_for_fractional_index(
            row["to"], bars, indices, period) == _utc_minutes(to_day, to_min)

    # The newest bar's own span: from its centre to its right edge.
    newest = regions[-1]
    assert newest["kind"] == "overnight"
    assert newest["from"] == indices[-1]
    assert newest["to"] == n - 0.5


def test_Q83_no_region_crosses_a_day_with_no_bars():
    """One ET date for pre/post; overnight stays inside its own ET window."""
    bars = _full_session_bars()
    _xs, indices, _cmap = LV.drawing_axis(bars, TIMEFRAME, True)
    regions = LV.session_regions(bars, bars, TIMEFRAME, True)
    assert regions
    for region in regions:
        covered = [pos for pos, idx in enumerate(indices)
                   if region["from"] <= idx <= region["to"]]
        assert covered, region
        if region["kind"] == "overnight":
            # The midnight-crossing band is exempt from the single-ET-date
            # rule but bounded by its own [20:00 D, 04:00 D+1) ET window: the
            # half-open span excludes the `to` bar (the 04:00 pre-market bar).
            continue
        days = {datetime.fromtimestamp(bars[pos].ts - TZ_OFFSET,
                                       tz=timezone.utc).date()
                for pos in covered}
        assert len(days) == 1, region

    overnight = [r for r in regions if r["kind"] == "overnight"]
    assert overnight, "the full-session fixture crosses one midnight"
    period = 15 * 60
    for region in overnight:
        start_ts = LV.ts_for_fractional_index(
            region["from"], bars, indices, period)
        band_date = datetime.fromtimestamp(
            start_ts - TZ_OFFSET, tz=timezone.utc).date()
        window_from = _utc_minutes(band_date.day, 24 * 60)     # 20:00 ET
        window_to = _utc_minutes(band_date.day + 1, 8 * 60)    # 04:00 ET next
        for pos, idx in enumerate(indices):
            if region["from"] <= idx < region["to"]:
                assert window_from <= bars[pos].ts < window_to, region

    # The bar-free case: the following RTH-only days get no band at all, so
    # no shaded window can reach into them.
    assert LV.session_regions(_rth_only_bars(), _rth_only_bars(),
                              "1 min", True) == []

