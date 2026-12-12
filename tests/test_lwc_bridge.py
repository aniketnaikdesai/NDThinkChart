"""tests/test_lwc_bridge.py — P6-T04 Phase 2 runtime + self-healing bridge.

Offline ``QWebEngineView`` host (vendored v5.2.x via ``ndt://``, deny-default
interceptor, attribution) and the batched ``QWebChannel`` ``LwBridge``
(``{v:1,ops:[]}`` column-array ops, queue-until-ready, ~33 ms live coalesce,
full op-log replay after ``renderProcessTerminated``).

Webengine-gated cases (DG88/A110/AP-P6-4) carry ``@pytest.mark.webengine``
and skip — never red — where Chromium is unavailable; every skip names its
manual-checklist counterpart.
"""

import ast
import json
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from ui import lwc_bridge as LB
from ui import lwc_host as LH

REPO = Path(__file__).resolve().parent.parent
LWC_DIR = REPO / "chart_assets" / "lwc"

MANUAL_HOST = (
    "manual: P6-04 checklist §offline-host on a Chromium box "
    "(DG88 webengine viability probe)"
)
MANUAL_INTERCEPTOR = (
    "manual: P6-04 checklist §deny-default on a Chromium box "
    "(https/http blocked, ndt allowed)"
)
MANUAL_RECOVERY = (
    "manual: P6-04 checklist §renderer-recovery on a Chromium box "
    "(kill renderer, series re-renders with no dup/loss)"
)

GATED = [
    "test_interceptor_wired_blocks_non_ndt",
    "test_host_loads_ndt_chart_offline",
    "test_render_terminated_recovery_wired",
]


def _bars(ts0=1_700_000_000, n=5, step=60):
    return [
        SimpleNamespace(
            ts=ts0 + i * step,
            open=100.0 + i,
            high=101.0 + i,
            low=99.0 + i,
            close=100.5 + i,
            volume=1000 + i,
        )
        for i in range(n)
    ]


# ── T11 · offline / interceptor (AC1) ─────────────────────────────────────


class TestOfflineInterceptor:
    def test_version_pin_asserted(self):
        pinned = LH.LWC_PINNED_VERSION
        declared = (LWC_DIR / "VERSION").read_text(encoding="utf-8").strip()
        assert pinned == declared, "host pin must equal the VERSION file"
        assert pinned == "5.2.1", "this wave pins the v5.2.x tree at 5.2.1"
        header = (LWC_DIR / "lightweight-charts.standalone.production.js").read_text(
            encoding="utf-8"
        )[:600]
        assert f"v{pinned}" in header, "vendored header must declare the pin"

    def test_ndt_registered_before_qapp_ordering_probe(self):
        """Fresh interpreter: register before any QApplication → True."""
        code = (
            "import sys; sys.path.insert(0, %r);"
            "from ui.lwc_host import register_ndt_scheme;"
            "sys.stdout.write(str(register_ndt_scheme()))" % str(REPO)
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            cwd=str(REPO),
            timeout=120,
        )
        assert proc.returncode == 0, proc.stderr[-2000:]
        assert proc.stdout.strip() == "True", (
            "ndt:// must register before QApplication "
            f"(got {proc.stdout.strip()!r})"
        )

    def test_interceptor_ndt_allowed_rest_blocked(self):
        assert LH.is_request_allowed("ndt://lwc/chart.html")
        assert LH.is_request_allowed("ndt://lwc/envelope.js")
        assert LH.is_request_allowed("qrc:///qtwebchannel/qwebchannel.js")
        for blocked in (
            "https://unpkg.com/lightweight-charts",
            "http://localhost:8000/chart.html",
            "http://127.0.0.1/x.js",
            "file:///etc/passwd",
            "ftp://example.com/x",
            "not a url at all !!!",
        ):
            assert not LH.is_request_allowed(blocked), blocked

    def test_attribution_present(self):
        assert (LWC_DIR / "ATTRIBUTION.md").is_file()
        text = LH.attribution_text()
        assert LH.LWC_PINNED_VERSION in text
        assert "Apache" in text

    def test_airplane_run_no_network_surface(self):
        """Our loader files reference no remote URL; our modules import no
        network stack — the suite passes with no network (airplane)."""
        for name in ("chart.html", "chart.js", "envelope.js"):
            src = (LWC_DIR / name).read_text(encoding="utf-8")
            assert "https://" not in src and "http://" not in src, name
            assert "unpkg" not in src and "cdn" not in src.lower(), name
        for mod in ("ui/lwc_host.py", "ui/lwc_bridge.py"):
            src = (REPO / mod).read_text(encoding="utf-8")
            assert "import socket" not in src, mod
            assert "urllib.request" not in src, mod
            assert "import requests" not in src, mod

    def test_focus_keyboard_model_named(self):
        assert LH.FOCUS_KEYBOARD_MODEL.startswith("lwc-focus-forward-v1")


# ── T12 · batch shape (AC1) ───────────────────────────────────────────────


class TestBatchShape:
    def test_envelope_is_exactly_v1_ops(self):
        b = LB.LwBridge()
        b.set_ready(True)
        holder = {}

        def _capture(e):
            holder["env"] = e

        b.opsEmitted.connect(_capture)
        b.send_ops([LB.candles_set_op(_bars())])
        env = b.flush()
        assert env is not None
        assert set(env.keys()) == {"v", "ops"}
        assert env["v"] == 1 == LB.ENVELOPE_VERSION
        assert isinstance(env["ops"], list)
        cols = env["ops"][0]["cols"]
        assert set(cols) == {"ts", "open", "high", "low", "close"}
        assert all(isinstance(v, list) for v in cols.values())

    def test_queue_until_ready_holds_pre_ready_ops(self):
        """DG134: the page-ready transition is the one delivery path.

        Ops accepted before ready are logged and queued for the counters; the
        transition delivers them from ``_op_log`` — never beside it.
        """
        b = LB.LwBridge()
        seen = []
        b.opsEmitted.connect(seen.append)
        bars = _bars()
        b.send_ops([LB.candles_set_op(bars), LB.volume_set_op(bars)])
        assert seen == [], "nothing may cross before ready"
        assert b.counters()["queued"] == 2
        assert b.counters()["queue_depth_max"] == 2
        env = b.handle_page_ready()
        assert env is not None and len(env["ops"]) == 2
        assert len(seen) == 1, "one envelope, delivered once"
        assert b.counters()["received"] == 2

    def test_live_coalesce_bounds_tick_crossing(self):
        b = LB.LwBridge()
        b.set_ready(True)
        seen = []
        b.opsEmitted.connect(seen.append)
        bar = _bars(n=1)[0]
        ticks = 300
        for i in range(ticks):
            bar = SimpleNamespace(
                ts=bar.ts, open=bar.open, high=bar.high + 0.01,
                low=bar.low, close=bar.close + 0.01, volume=bar.volume,
            )
            b.send_ops([LB.candle_update_op(bar)])
        assert LB.COALESCE_MS == 33, "~33 ms live window is the contract"
        assert b.counters()["coalesced"] == ticks - 1
        env = b.flush()
        assert env is not None and len(env["ops"]) == 1
        assert env["ops"][0]["cols"]["ts"] == [bar.ts]
        assert seen and len(seen) == 1, "one crossing for the whole burst"

    def test_distinct_forming_bars_do_not_merge(self):
        b = LB.LwBridge()
        b.set_ready(True)
        b.send_ops([LB.candle_update_op(x) for x in _bars(n=3)])
        env = b.flush()
        assert env is not None and len(env["ops"]) == 3


# ── T13 · replay identity (AC2) ───────────────────────────────────────────


class TestReplayIdentity:
    def _drive_session(self, b):
        bars = _bars()
        b.set_ready(True)
        b.send_ops([LB.candles_set_op(bars), LB.volume_set_op(bars)])
        assert b.flush() is not None
        live = SimpleNamespace(ts=bars[-1].ts + 60, open=1, high=2,
                               low=0.5, close=1.5, volume=7)
        for i in range(5):  # live storm on one forming bar
            live = SimpleNamespace(ts=live.ts, open=1, high=2 + i * 0.1,
                                   low=0.5, close=1.5 + i * 0.1, volume=7)
            b.send_ops([LB.candle_update_op(live)])
        assert b.flush() is not None
        return bars, live

    def test_replay_identity_no_dup_no_loss(self):
        b = LB.LwBridge()
        emitted = []
        b.opsEmitted.connect(emitted.append)
        bars, live = self._drive_session(b)
        expected = [(x.ts, x.open, x.high, x.low, x.close) for x in bars]
        expected.append((live.ts, live.open, live.high, live.low, live.close))

        b.handle_render_terminated()  # simulate renderProcessTerminated
        assert not b.is_ready
        replay_env = b.handle_page_ready()
        assert replay_env is not None
        assert replay_env["v"] == 1
        assert b.counters()["replays"] == 1

        rows = LB.apply_ops_to_bars(replay_env["ops"])
        assert rows == expected, "no duplicated or lost bars after replay"
        ts = [r[0] for r in rows]
        assert ts == sorted(set(ts))

    def test_replay_is_idempotent(self):
        b = LB.LwBridge()
        bars, live = self._drive_session(b)
        b.handle_render_terminated()
        first = b.handle_page_ready()
        second = b.handle_page_ready()
        assert LB.apply_ops_to_bars(first["ops"]) == LB.apply_ops_to_bars(
            second["ops"]
        )
        assert len(LB.apply_ops_to_bars(second["ops"])) == len(bars) + 1

    def test_replay_log_returns_full_history(self):
        b = LB.LwBridge()
        b.set_ready(True)
        b.send_ops([LB.candles_set_op(_bars(n=2))])
        b.flush()
        log = b.replay_log()
        assert len(log) == 1 and log[0]["op"] == "set_bars"
        log.clear()
        assert len(b.replay_log()) == 1, "replay_log returns a copy"


# ── T14 · marker audit (AC3) ──────────────────────────────────────────────


class TestMarkerAudit:
    def test_webengine_marker_registered(self):
        text = (REPO / "pytest.ini").read_text(encoding="utf-8")
        assert "webengine" in text, "pytest.ini must register the marker"

    def test_gated_cases_carry_the_mark(self):
        for name in GATED:
            fn = globals()[name]
            marks = [m.name for m in getattr(fn, "pytestmark", [])]
            assert "webengine" in marks, f"{name} must be @pytest.mark.webengine"

    def test_backpressure_counters_present_from_day_one(self):
        c = LB.LwBridge().counters()
        for key in ("received", "queued", "coalesced", "emitted",
                    "emissions", "replays", "queue_depth_max"):
            assert key in c, key


@pytest.mark.webengine
@pytest.mark.skipif(
    not LH.HAS_WEBENGINE,
    reason="no QtWebEngine here — " + MANUAL_INTERCEPTOR,
)
def test_interceptor_wired_blocks_non_ndt():
    from PyQt6.QtCore import QUrl

    seen = []

    class _Info:
        def __init__(self, url):
            self._url = QUrl(url)

        def requestUrl(self):
            return self._url

        def block(self, on):
            seen.append((self._url.toString(), bool(on)))

    ic = LH.LwcRequestInterceptor()
    chart_url = "ndt://lwc/chart.html"
    non_ndt = [
        "https://example.com/x.js",
        "http://127.0.0.1/x.js",
        "file:///etc/passwd",
    ]
    for url in [chart_url, *non_ndt]:
        ic.interceptRequest(_Info(url))

    # The real engine dispatches from its own IO thread, so arrival order is not
    # part of the contract — the per-URL verdict is. The interceptor implements
    # deny-default by calling ``block(True)`` only (Qt's default is allow), so
    # an allowed URL may carry no verdict at all.
    verdicts = dict(seen)
    assert len(verdicts) == len(seen), f"a request was intercepted twice: {seen}"

    assert verdicts.get(chart_url, False) is False, (
        f"the offline ndt:// chart URL must be allowed (seen: {seen})"
    )
    allowed = {url for url, blocked in verdicts.items() if not blocked}
    assert allowed <= {chart_url}, (
        "deny-default violated — non-ndt URLs were allowed: "
        f"{sorted(allowed - {chart_url})} (seen: {seen})"
    )
    not_blocked = sorted(set(non_ndt) - {url for url, on in verdicts.items() if on})
    assert not_blocked == [], (
        f"every non-ndt URL must be blocked, these were not: {not_blocked} "
        f"(seen: {seen})"
    )


@pytest.mark.webengine
@pytest.mark.skipif(
    not LH.HAS_WEBENGINE,
    reason="no QtWebEngine here — " + MANUAL_HOST,
)
def test_host_loads_ndt_chart_offline():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    bridge = LB.LwBridge()
    host = LH.LwcHost(bridge)
    assert host.host_url() == "ndt://lwc/chart.html"
    assert LH.FOCUS_KEYBOARD_MODEL.startswith("lwc-focus-forward-v1")


@pytest.mark.webengine
@pytest.mark.skipif(
    not LH.HAS_WEBENGINE,
    reason="no QtWebEngine here — " + MANUAL_RECOVERY,
)
def test_render_terminated_recovery_wired():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    bridge = LB.LwBridge()
    host = LH.LwcHost(bridge)
    assert hasattr(host, "_on_render_terminated")
    assert hasattr(bridge, "handle_render_terminated")
    assert hasattr(bridge, "handle_page_ready")


# ── T15 · residue scan (AC4, renderer-only boundary) ───────────────────────


class TestRendererBoundary:
    SOURCES = ["ui/lwc_host.py", "ui/lwc_bridge.py"]

    FORBIDDEN = [
        "from ibkr", "import ibkr", "ibkr.",
        "sqlite", "QSettings",
        "placeOrder", "cancelOrder", "OrderRate", "UserOrder",
        "watchlist", "dock", "pyqtgraph",
        "stop_loss", "take_profit",
        "unpkg", "jsdelivr", "cdnjs", "cdn.",
        "http://", "https://",
    ]

    def test_no_out_of_scope_surface(self):
        hits = []
        for rel in self.SOURCES:
            src = (REPO / rel).read_text(encoding="utf-8")
            for token in self.FORBIDDEN:
                if token in src:
                    hits.append(f"{rel}: {token!r}")
        assert hits == [], f"out-of-scope residue: {hits}"

    def test_no_db_store_or_service_wiring(self):
        for rel in self.SOURCES:
            src = (REPO / rel).read_text(encoding="utf-8")
            assert "get_bars" not in src and "save_bars" not in src, rel
            assert "BarCache" not in src and "session_service" not in src, rel


# ── P25-T1 · set_partial directive (S-P25-2 transport half) ────────────────


class TestPartialDirective:
    def test_set_partial_shape_and_reconstruction(self):
        valid = {"op": "set_partial", "ts": 1_700_000_000, "partial": True}
        LB._check_op_shape(valid)  # the valid directive raises nothing

        malformed = [
            {"op": "set_partial", "ts": None, "partial": True},
            {"op": "set_partial", "ts": 1_700_000_000, "partial": "yes"},
            {
                "op": "set_partial", "ts": 1_700_000_000, "partial": True,
                "series": "candles",
            },
            {
                "op": "set_partial", "ts": 1_700_000_000, "partial": True,
                "cols": {"ts": [1_700_000_000]},
            },
        ]
        for bad in malformed:
            with pytest.raises(ValueError):
                LB._check_op_shape(bad)

        bars = _bars()
        ops = [LB.candles_set_op(bars), LB.candle_update_op(bars[-1])]
        with_marker = ops + [
            {"op": "set_partial", "ts": bars[-1].ts, "partial": True},
            {"op": "set_partial", "ts": bars[-1].ts, "partial": False},
        ]
        # The directive carries no series: the reconstruction is identical.
        assert LB.apply_ops_to_bars(with_marker) == LB.apply_ops_to_bars(ops)


# ── P33-T11 · D122 channel supersession, replay idempotence, the pin ───────
#
# S-P33-12: each channel retains its last replace-all batch per name; the
# interaction channel retains the last op per durable key (router mode, tool,
# active group, timezone, price pin) and drops gestures (``symbol_change``,
# ``zoom``, ``reset_view``). The wire contract — the ``{v, channel, ops}``
# envelope, ``ENVELOPE_VERSION`` and ``CHANNELS`` — is untouched; the only
# addition is the ``price_pin`` op kind.
#
# A drawing drag is not an interaction op: ``drag_drawing`` rides the
# ``drawings`` channel, is retained there per drawing id, and is
# replay-idempotent under the page's ``replaceGeometry``.


def _study_ops(names=("sma:0", "sma:1"), n=5):
    from ui import lwc_view as LV

    ts = [1_700_000_000 + i * 60 for i in range(n)]
    values = [100.0 + i for i in range(n)]
    return [LV.study_op(name, ts, values) for name in names]


def test_p33_t11_01_channel_logs_supersede_and_memory_counts_them(qapp):
    """AC-D122.1: 1,000 publishes leave each channel at its last batch.

    The retained ops are constant (independent of publish count) and
    ``memory_bytes`` reports them through the new ``channel_logs`` bucket, so
    the ledger stops under-reporting.
    """
    from ui import lwc_view as LV

    view = LV.LwcChartView(tz_offset=0.0)
    bridge = view.bridge
    bridge.set_ready(True)

    last: dict = {}
    first_lengths: dict = {}
    for i in range(1000):
        n = 1 + (i % 5)
        batches = {
            "studies": _study_ops(n=n),
            "overlays": [LV.overlay_op("session", [])],
            "alarms": [LV.alarm_op([])],
            "drawings": [{"op": "set_drawings",
                          "series": "drawings", "items": []}],
            "interaction": [
                {"op": "set_timezone", "mode": "Eastern Time"},
                {"op": "router_mode", "mode": "ZOOMING",
                 "intent": "enter_zoom", "refused": False},
                {"op": "zoom", "step": 1},
                {"op": "router_mode", "mode": "IDLE",
                 "intent": "symbol_change", "refused": False},
            ],
        }
        for channel, batch in batches.items():
            bridge.send_channel(channel, batch)
            last[channel] = batch
        if i == 0:
            first_lengths = {name: len(bridge._channel_logs[name])
                             for name in batches}

    retained = {name: len(ops) for name, ops in bridge._channel_logs.items()}
    # Retained == the last batch's ops for every channel (the durable subset
    # for interaction: the timezone and the router mode, never the gesture),
    # and the same count as after the very first publish — no growth.
    for channel, batch in last.items():
        expected = 2 if channel == "interaction" else len(batch)
        assert retained[channel] == expected, (
            f"{channel}: retained {retained[channel]}, last batch {expected}")
        assert retained[channel] == first_lengths[channel], (
            f"{channel}: grew from {first_lengths[channel]} "
            f"to {retained[channel]} over 1,000 publishes")
    assert retained == {
        "studies": 2, "interaction": 2, "alarms": 1, "drawings": 1,
        "overlays": 1,
    }

    reported = view.memory_bytes()["buckets"]["channel_logs"]
    assert reported == bridge.channel_log_bytes()
    assert reported > 0


def test_p33_t11_02_replay_cannot_refit_the_viewport_and_keeps_the_pin(qapp):
    """AC-D122.2: a reload replays no viewport/gesture op and keeps the pin.

    A switch intent, a zoom and a reset are logged live but never retained;
    the page's pin is replayed once as ``price_pin``, so a reload restores
    the pin without a historical ``fitToWidth()`` or a re-armed
    ``pendingSymbolChange``.
    """
    from ui import lwc_view as LV

    view = LV.LwcChartView(tz_offset=0.0)
    view.set_symbol("AAA")
    bridge = view.bridge

    # Live session: a switch gesture, a zoom, a reset and a durable mode.
    view._publish_interaction_op(
        {"op": "router_mode", "mode": "IDLE",
         "intent": "symbol_change", "refused": False})
    view.handle_control("zoom-in")
    view.handle_control("reset")
    view.handle_control("magnifier", True)
    # The page reports its pin once (the new Q-20 slot, JSON string payload).
    bridge.pricePinReported(json.dumps(
        {"range": {"min": 10.0, "max": 20.0}}))

    envelopes = []
    bridge.channelOpsJson.connect(
        lambda payload: envelopes.append(json.loads(payload)))
    bridge.handle_render_terminated()
    bridge.handle_page_ready()

    interaction = [env for env in envelopes
                   if env["channel"] == "interaction"][-1]
    ops = interaction["ops"]
    kinds = [op["op"] for op in ops]
    # No gesture and no viewport directive survives: the only viewport
    # changes in the channel are the gestures themselves.
    assert "zoom" not in kinds
    assert "reset_view" not in kinds
    assert "set_visible_range" not in kinds
    assert not any(op.get("intent") == "symbol_change" for op in ops)
    # The durable state — and exactly one copy of the page's pin.
    assert [op for op in ops if op["op"] == "price_pin"] == [
        {"op": "price_pin", "range": {"min": 10.0, "max": 20.0}}]
    assert [op["op"] for op in ops if op["op"] == "router_mode"] == [
        "router_mode"]

    # A second transition replays the same state: no growth, no drift.
    again = []
    bridge.channelOpsJson.connect(
        lambda payload: again.append(json.loads(payload)))
    bridge.handle_page_ready()
    second = [env for env in again if env["channel"] == "interaction"][-1]
    assert second["ops"] == ops

    # A pin belonging to another symbol is never replayed as a live pin: the
    # retained durable op is an explicit clear for the new symbol.
    view.set_symbol("BBB")
    envelopes.clear()
    bridge.handle_page_ready()
    interaction = [env for env in envelopes
                   if env["channel"] == "interaction"][-1]
    assert [op for op in interaction["ops"]
            if op["op"] == "price_pin"] == [
        {"op": "price_pin", "range": None}]


def test_p33_t11_03_durable_state_replays_once_in_order(qapp):
    """AC-D122.3: durable state replays once, in order; gestures do not."""
    from ui import lwc_view as LV

    view = LV.LwcChartView(tz_offset=0.0)
    view.set_symbol("AAA")
    bridge = view.bridge

    view._publish_interaction_op(
        {"op": "router_mode", "mode": "ZOOMING",
         "intent": "enter_zoom", "refused": False})
    view.set_drawing_tool("trendline")
    view._publish_interaction_op(
        {"op": "set_active_group", "group_id": 4, "color": "#abc123"})
    view.set_timezone("Eastern Time")
    bridge.pricePinReported(json.dumps(
        {"range": {"min": 1.5, "max": 2.5}}))
    # Gestures: a symbol change, a zoom and a reset.
    view._publish_interaction_op(
        {"op": "router_mode", "mode": "IDLE",
         "intent": "symbol_change", "refused": False})
    view.handle_control("zoom-in")
    view.handle_control("reset")

    envelopes = []
    bridge.channelOpsJson.connect(
        lambda payload: envelopes.append(json.loads(payload)))
    bridge.handle_page_ready()
    ops = [env for env in envelopes
           if env["channel"] == "interaction"][-1]["ops"]

    assert [op["op"] for op in ops] == [
        "router_mode", "router_mode", "set_active_group", "set_timezone",
        "price_pin",
    ]
    # Each durable key appears exactly once, in publish order.
    assert [op["op"] for op in ops if op.get("tool")] == ["router_mode"]
    assert any(op.get("tool") == "trendline" for op in ops)
    assert any(op.get("mode") == "ZOOMING" for op in ops)
    assert [op["op"] for op in ops if op["op"] == "set_active_group"] == [
        "set_active_group"]
    assert [op["op"] for op in ops if op["op"] == "set_timezone"] == [
        "set_timezone"]
    assert "zoom" not in [op["op"] for op in ops]
    assert "reset_view" not in [op["op"] for op in ops]
    assert not any(op.get("intent") == "symbol_change" for op in ops)


def test_p33_t11_04_wire_contract_unchanged_and_price_pin_passes(qapp):
    """AC-D122.4: the envelope, version and channels are untouched.

    The ``price_pin`` op rides the existing interaction channel's
    ``{v, channel, ops}`` envelope; the page handler applies it through the
    same provider path as the magnifier.
    """
    from ui import lwc_view as LV  # noqa: F401  (loads the op builders)

    assert LB.ENVELOPE_VERSION == 1
    assert LB.CHANNELS == ("studies", "interaction", "alarms", "drawings",
                           "overlays")

    bridge = LB.LwBridge()
    bridge.set_ready(True)
    seen = []
    bridge.channelOpsJson.connect(lambda payload: seen.append(payload))
    pin = {"op": "price_pin", "range": {"min": 10.0, "max": 20.0}}
    bridge.send_channel("interaction", [pin])

    assert len(seen) == 1
    env = json.loads(seen[0])
    assert set(env) == {"v", "channel", "ops"}
    assert env["v"] == 1 == LB.ENVELOPE_VERSION
    assert env["channel"] == "interaction"
    assert env["ops"] == [pin]

    # The page side of the same op kind is the existing interaction handler's
    # terminal stage: it applies the pin and clears it, never forwards it.
    js = (LWC_DIR / "chart.js").read_text(encoding="utf-8")
    assert 'op.op === "price_pin"' in js
    assert "pinPriceRange(pinRange.min, pinRange.max)" in js
    assert "function reportPricePin()" in js
    assert "pricePinReported" in js


# ── P33-T20 · the replay-drop invariant in both code-owned declarations ────
#
# ESC-160: the module docstring and this file's P33-T11 comment are the only
# code-owned statements of which interaction ops a page-ready replay drops.
# The guard reads those two files only — a docs/wave occurrence cannot redden
# it — and its needle is assembled at runtime so it never flags its own source.

_DROP_RE = re.compile(r"\b(?:drops?|dropped|dropping)\b", re.IGNORECASE)
_DRAG_RE = re.compile(r"\b" + "dra" + "g" + r"\b", re.IGNORECASE)
_GUARD_SOURCES = ("ui/lwc_bridge.py", "tests/test_lwc_bridge.py")


def _drag_dropped_decls(text: str, rel: str) -> list[tuple[int, str]]:
    """Return ``(lineno, rendered)`` for offending gesture clauses.

    A line counts when the assembled word sits within three lines of a
    drop verb; ``rendered`` carries ``rel:lineno`` so a red guard names the
    file that holds it.
    """
    lines = text.splitlines()
    drop_lines = [i for i, line in enumerate(lines) if _DROP_RE.search(line)]
    hits = []
    for i, line in enumerate(lines):
        if not _DRAG_RE.search(line):
            continue
        if any(abs(i - j) <= 3 for j in drop_lines):
            hits.append((i + 1, f"{rel}:{i + 1}: {line.strip()}"))
    return hits


def test_p33_t20_01_dropped_intent_declarations_are_consistent():
    """AC-160.1: both code-owned declarations name exactly the dropped ops."""
    bridge = (REPO / "ui/lwc_bridge.py").read_text(encoding="utf-8")
    match = re.search(r"while dropping gesture intents \(([^)]*)\)", bridge)
    assert match, "the module docstring's dropped-intent clause is missing"
    dropped = {tok.strip().strip("`") for tok in match.group(1).split(",")}
    assert dropped == {"symbol_change", "zoom", "reset_view"}

    doc = ast.get_docstring(ast.parse(bridge)) or ""
    assert "drag_drawing" in doc
    assert "``drawings`` channel" in doc
    assert "per drawing id" in doc
    assert "replay-idempotent" in doc
    assert "replaceGeometry" in doc

    offenders = _drag_dropped_decls(bridge, "ui/lwc_bridge.py")
    offenders += _drag_dropped_decls(
        (REPO / "tests/test_lwc_bridge.py").read_text(encoding="utf-8"),
        "tests/test_lwc_bridge.py")
    assert offenders == [], f"stale dropped-gesture clause: {offenders}"


def test_p33_t20_02_drag_is_never_a_dropped_interaction_intent():
    """AC-160.2: the guard reddens on a stale clause without touching a file."""
    assert _GUARD_SOURCES == ("ui/lwc_bridge.py", "tests/test_lwc_bridge.py")
    real = []
    for rel in _GUARD_SOURCES:
        real += _drag_dropped_decls(
            (REPO / rel).read_text(encoding="utf-8"), rel)
    assert real == [], f"stale dropped-gesture clause: {real}"

    pre_fix = (
        "  retain only the last replace-all batch per name, and ``interaction``"
        " only\n"
        "  the last op per durable key (router mode, active drawing tool, active"
        " group,\n"
        "  timezone, price pin) while dropping gesture intents (``symbol_change``,"
        " an\n"
        "  in-" + "flight" + " dra" + "g, ``zoom``, ``reset_view``). A replay is"
        " therefore\n"
        "  state, not a re-run of history.\n"
    )
    hits = _drag_dropped_decls(pre_fix, "synthetic_pre_fix.py")
    assert hits, "the guard did not redden on the pre-fix bullet"
    assert hits[0][1].startswith("synthetic_pre_fix.py:4:")


def test_p33_t20_03_retention_behaviour_is_unchanged():
    """AC-160.3: description-only — the retention truth the prose claims."""
    assert LB._GESTURE_INTERACTION_OPS == frozenset({"zoom", "reset_view"})
    key = LB.LwBridge._interaction_state_key
    assert key({"op": "zoom", "step": 1}) is None
    assert key({"op": "reset_view"}) is None
    assert key({"op": "router_mode", "mode": "IDLE",
                "intent": "symbol_change"}) is None
    assert key({"op": "router_mode", "mode": "IDLE"}) == (
        "router_mode", "mode")
    assert key({"op": "set_timezone", "mode": "Eastern Time"}) == (
        "timezone",)
    assert key({"op": "price_pin", "range": None}) == ("price_pin",)
    assert LB.LwBridge._channel_state_key(
        "drawings", {"op": "drag_drawing", "id": 7}) == ("drag_drawing", 7)
    assert LB.ENVELOPE_VERSION == 1
    assert LB.CHANNELS == ("studies", "interaction", "alarms", "drawings",
                           "overlays")

