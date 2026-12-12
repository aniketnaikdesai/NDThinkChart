import logging
import threading
import time
from copy import deepcopy
from datetime import datetime, timezone
try:
    from zoneinfo import ZoneInfo
except ImportError:
    from backports.zoneinfo import ZoneInfo

_EASTERN = ZoneInfo("America/New_York")


def _eastern_offset(now: datetime | None = None) -> int:
    """Return the chart's ``utcOffset`` for Eastern Time (positive = behind UTC).

    EDT (UTC-4) -> 14400, EST (UTC-5) -> 18000. Uses live DST.
    """
    ts = now if now is not None else datetime.now(_EASTERN)
    return -int(ts.utcoffset().total_seconds())  # type: ignore[union-attr]
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QLineEdit, QComboBox,
    QStatusBar, QDockWidget, QSplitter, QScrollArea, QFrame,
    QSizePolicy,
)
from PyQt6.QtCore import Qt, QSettings, QTimer, QEvent
from PyQt6.QtGui import QKeySequence, QShortcut

from config import settings
from ibkr.client import IBApiClient, ConnectionState, DisconnectClass
from ibkr.market_data import MarketDataManager, TIMEFRAME_CONFIG
from ibkr.realtime_bars import RealtimeBarsManager
from ibkr.contracts import (
    get_contract_for_symbol,
    get_index_contract,
    get_option_contract,
    get_probe_contract,
    is_futures_root,
    select_zero_dte_series,
    today_expiry_yyyymmdd,
    SPX_OPTION_SYMBOL,
)
from ibkr.error_codes import IBKRNotReady
from ibkr.utils import parse_ibkr_date
from ibkr.pacing import PacingExceeded
from ibkr.subscription_manager import (
    OPTION_LEGS,
    RT_BARS,
    S0_TICKS,
    SubscriptionManager,
)
from ibkr.stream_health import MAX_RETRY_ATTEMPTS, StreamHealth, StreamState
from ui.chart_view import create_chart_view
from services.chart_model import ChartMode
from ui.watchlist_panel import (
    WatchlistPanel,
    WATCHLIST_MIN_WIDTH,
    DEFAULT_WATCHLIST_WIDTH,
    WATCHLIST_WIDTH_KEY,
    load_watchlist_width,
    save_watchlist_width,
    clamp_watchlist_width,
    watchlist_max_width,
    should_load_on_double_click,
    normalise_symbol,
    symbol_in_list,
)
from ui.dock_layout import (
    CHART_MIN_WIDTH,
    RIGHT_DOCK_MIN_WIDTH,
    WATCHLIST_COLLAPSED_WIDTH,
    right_dock_max_width,
    plan_dock_widths,
    plan_watchlist_width,
)
from ui.studies_dialog import StudiesDialog, DEFAULT_STUDIES
from ui.alarm_dialog import AlarmDialog
from ui.drawing_groups_dialog import DrawingGroupsDialog
from ui.visual_conventions import apply_toolbar_stylesheet, set_button_active
from ui.option_spreads_panel import OptionSpreadsPanel
from services.option_ladder import (
    LegKey,
    SIDE_CCS,
    SIDE_PCS,
    format_ask,
    format_bid,
    format_delta,
    format_gamma,
    ladder_pairs,
)
from services.option_spread_engine import SpreadEngine
from ui.toast import Toast
from ui.ticker_session import TickerSession
from data.alarm_store import AlarmStore
from data.models import Bar
from data.bar_cache import BarCache
from data.bar_aggregator import BarAggregator, TIMEFRAME_SECONDS
from data.study_store import StudyStore
from data.drawing_store import DrawingStore
from data.db import db
from services.alarm_service import evaluate_alarms
from services.drawing_service import DEFAULT_DRAWING_COLOR
from services.sound_service import SoundService
from services.backfill_service import (
    find_missing_spans, floor_bar_budget, futures_trading_days, plan_requests,
    present_days,
)
from services.time_collapse_service import is_daily_or_coarser
from services.market_calendar import (
    session_windows,
    trading_days,
)
from services.contract_lookup_service import ContractLookupService
from services.md_line_guard import assess as md_assess

_LOG = logging.getLogger(__name__)

#: P31 (D105/A254): the tickPrice type that advances a forming candle —
#: ``LAST``. Bid/ask/size types are ignored; ``tick_size`` gains no consumer
#: (a tick never carries volume).
_LAST_TRADE_TICK_TYPE = 4

#: P17-T3 (S-P17-3): inventoried historical-request error codes. Any of these
#: arriving on a cancel-tagged superseded reqId is a cancel acknowledgement
#: (debug-only: no status-bar, no shortfall, no pacing event). On a fresh
#: reqId each keeps its existing handling (162 retries once via the shared
#: allowance; 200/399/504 stay fatal per ``classify_error``).
_SUPERSEDED_HISTORICAL_ACK_CODES = frozenset({162, 321, 200, 399, 504})

#: D27.9: upper bound (seconds) on the trailing 5-sec priming fetch. Sub-2h
#: periods are covered exactly; larger periods prime the trailing window.
_PRIME_MAX_SPAN_S = 7_200

#: P15-W1 (S-P15-1): single-shot backfill-wave expiry bound (milliseconds).
#: The verdict fires once per wave at T0+10 s from the stamped-once
#: ``_backfill_wave_start`` baseline and acts only when the wave is still
#: incomplete. Completion exactly at T0+10.0 s counts as complete
#: (single-sided bound — the handler no-ops once nothing is in flight).
_BACKFILL_EXPIRY_BOUND_MS = 10_000

#: S-P28-12/AC-P28-03-4: the transport-gated re-check interval (milliseconds).
#: A retry callback that finds the transport not ready re-arms at this fixed
#: interval and spends NO retry attempt: the ladder is advanced only for a
#: request the transport can carry, so the terminal state is structurally
#: unreachable while disconnected (the reconnect replay is the reset).
_RT_RECHECK_MS = 5_000

# Default watchlist symbols — used only on first run before DB persistence
DEFAULT_WATCHLIST = ["AAPL", "TSLA", "SPY", "QQQ", "NVDA"]

#: QSettings sentinel (A52/DG44) marking the watchlist as configured. It is set
#: once the list has been persisted (seeded or explicitly saved) so that an
#: intentionally emptied watchlist is not re-seeded with ``DEFAULT_WATCHLIST``
#: on the next launch.
WATCHLIST_CONFIGURED_KEY = "watchlist/configured"

#: QSettings key for the persisted chart timezone choice (S-P22-2, Q103(a)).
#: Holds the mode string (``"UTC"`` / ``"Eastern Time"``), mirroring the
#: ``watchlist/width`` precedent. Written on every toggle flip, read at
#: startup for the main view and the D49.6 pop-out creation seed.
TIMEZONE_SETTING_KEY = "chart/timezone"

#: Timezone modes the toolbar toggle offers (S-P22-2).
TIMEZONE_MODES = ("UTC", "Eastern Time")

#: Startup fallback when nothing (or an unknown value) was persisted — never
#: a silent UTC default.
DEFAULT_TIMEZONE_MODE = "Eastern Time"

# ── D65 option-spread wiring (P23-05) ───────────────────────────────────────
#: One cadence evaluation per second (AC-D65.14): the only thing that moves the
#: ladder. Tick traffic and greeks coalesce into the zero-delay refresh instead.
OPTION_EVAL_INTERVAL_MS = 1000

#: AP-P23-21: the 16:15 ET cutoff is a window constant because
#: ``services/market_calendar.py`` models no SPX-option session; adding one is a
#: later phase's work, and the assumption stays visible here.
OPTION_CUTOFF_ET = (16, 15)
OPTION_CUTOFF_MESSAGE = (
    "The 0DTE SPXW chain is closed after 16:15 ET; the ladders are empty."
)
OPTION_CUTOFF_EMPTY_STATE = "0DTE chain closed (after 16:15 ET)"
OPTION_NO_0DTE_TEXT = "No 0DTE expiry today"
OPTION_EMPTY_TEXT = "No option spreads"
OPTION_CHAIN_REFUSED_MESSAGE = (
    "The 0DTE SPXW chain request was refused; the ladders are empty."
)
#: Q-74: a chain-discovery ERROR is not an empty expiry. The status line names
#: the IB error code (the only hard evidence a terminal run leaves behind) and
#: the empty label states the failure instead of claiming "No 0DTE expiry
#: today" — a factual claim about the chain that an error does not support.
OPTION_CHAIN_FAILED_MESSAGE = (
    "The 0DTE SPXW chain request failed (code {code}); the ladders are empty."
)
OPTION_CHAIN_FAILED_EMPTY_STATE = "0DTE chain request failed"
#: Q-74: every ``_option_chain_failed`` cause gets its own wording — never the
#: no-0DTE claim, and never "refused" when the truth is "not connected".
OPTION_CHAIN_UNKNOWN_INDEX_MESSAGE = (
    "The SPX index contract is unknown, so the 0DTE SPXW chain was not "
    "requested; the ladders are empty."
)
OPTION_CHAIN_UNKNOWN_INDEX_EMPTY_STATE = (
    "0DTE chain unavailable (unknown SPX index)"
)
OPTION_CHAIN_NOT_CONNECTED_MESSAGE = (
    "Not connected to TWS, so the 0DTE SPXW chain was not requested; "
    "the ladders are empty."
)
OPTION_CHAIN_NOT_CONNECTED_EMPTY_STATE = "0DTE chain unavailable (not connected)"
OPTION_CHAIN_LOOKUP_FAILED_MESSAGE = (
    "The 0DTE SPXW chain request could not be completed; the ladders are empty."
)
OPTION_CHAIN_LOOKUP_FAILED_EMPTY_STATE = "0DTE chain unavailable (lookup failed)"
OPTION_ENGINE_MIXED_TEXT = "no Delta/Gamma value is shown."


def read_persisted_timezone() -> str:
    """Return the persisted timezone mode, validated (S-P22-2).

    Unknown/corrupt values fall back to ``DEFAULT_TIMEZONE_MODE``. Uses a
    transient ``QSettings`` so the toolbar restores the choice before
    ``MainWindow._settings`` exists.
    """
    try:
        raw = QSettings("NDThinkChart", "NDThinkChart").value(
            TIMEZONE_SETTING_KEY)
    except Exception:
        return DEFAULT_TIMEZONE_MODE
    return raw if raw in TIMEZONE_MODES else DEFAULT_TIMEZONE_MODE

# Baseline minimum for the toolbar content row height (px). The actual row
# height is DERIVED from the content's sizeHint (see
# ``derived_toolbar_content_height``): the tallest child plus the row's
# vertical margins, never less than this baseline. A fixed 36 px assumed the
# default font metrics, so when the theme's "Sans Serif" family resolved to a
# fallback with taller metrics the row clipped the symbol input at the bottom.
# The ToolbarScroll wrapper is sized as the derived content height PLUS the
# horizontal scrollbar's own height, so the scrollbar still gets a reserved
# lane entirely below the content instead of overlapping descenders (D20).
TOOLBAR_CONTENT_HEIGHT = 36

#: D21.13 — baseline minimum width of the right region once BOTH of its panels
#: are collapsed to just their toggle buttons. The live value additionally
#: accounts for the two buttons' own ``sizeHint`` plus margins (see
#: ``MainWindow._compute_right_dock_collapsed_min_width``) but is always kept
#: below ``RIGHT_DOCK_MIN_WIDTH`` so the chart reclaims the vacated space.
RIGHT_DOCK_COLLAPSED_MIN_WIDTH = 150

#: Horizontal margins (px, per side) added to the collapsed region's buttons when
#: computing the collapsed minimum width (D21.13).
RIGHT_DOCK_COLLAPSED_MARGIN = 12

# D21.8 / AC-D21.8.2 — the status-bar hint shown while Alarm Mode is armed. It
# is shown with no timeout (persistent) so it stays visible until the mode ends,
# and is cleared/replaced on every exit path (button off, alarm placed, drawing
# tool selected, mode otherwise exited) so it never permanently masks a later
# status message. Single source of truth for the text (also imported by tests).
ALARM_MODE_STATUS_MESSAGE = "Alarm mode: click the chart to place a price alarm."


def chart_engine_failure_message(engine_name: str) -> str:
    """ESC-070: user-facing status text when the chart engine cannot start.

    Named in one place so the window's status bar and the visibility tests
    cannot drift on the wording; it always names the engine that failed.
    """
    return (
        f"Chart engine '{engine_name}' could not start — the chart is blank. "
        "See the log for details."
    )



def conn_badge_text(monitoring_paused: bool = False) -> tuple[str, str]:
    """S-P23-24: the badge states the connection, not the account.

    D26.5's paper/live derivation retired with the account path: the account
    id/type arrived on the account-summary stream this phase deletes
    (AC-D65.13), so no account source survives. The fail-fast live-port guard
    (``settings.check_live_port``) proves only that the *port* is the live one
    — a paper/demo account can sit on it — so a port-derived "Live" label
    would be exactly the hardcoded claim AC-D26.5 forbids. Returns
    (text, stylesheet-color).

    D40: ``monitoring_paused`` adds the owner-approved monitoring state —
    "Monitoring paused — TWS disconnected". Amber (warning), never green:
    the badge must not keep a connected appearance while paused.
    """
    if monitoring_paused:
        return "Monitoring paused — TWS disconnected", "#fbbf24"
    return "● Connected", "#34d399"


def _ibkr_end_date(ts: int) -> str:
    """Format as IBKR endDateTime yyyyMMdd-HH:mm:ss in UTC.

    The hyphenated format explicitly signals UTC to TWS and avoids
    warning 2174. The space-separated format is deprecated and
    treated as instrument local time zone.
    """
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y%m%d-%H:%M:%S")


def build_main_chart_view(tz_offset: float, editable: bool = True,
                          tz_mode: str | None = None):
    """Create the main chart view.

    ``ui.chart_view.create_chart_view`` is the one engine-selection
    authority and returns the LWC view unconditionally; the pre-LWC renderer
    was removed in P6-13 and its engine-name settings are read by deployment
    tooling only. The driver re-host below is a no-op kept for the pop-out's
    parallel shape: the factory already returns the LWC driver, so it falls
    straight through.

    ``tz_mode`` is the restored toolbar label (Q-81). The driver seeds its
    FIRST interaction op with it, so the page-ready replay reaches the
    restored zone before any row paints. The factory builds the driver from
    ``tz_offset`` alone; when that construction did not already seed exactly
    this label (the UTC case), the view is rebuilt with the label rather than
    mutated — one constructor, one boot op, no second setter.
    """
    view = create_chart_view(tz_offset=tz_offset, editable=editable)
    if getattr(view, "ENGINE_NAME", None) != "lwc":
        return view
    from ui.lwc_view import LwcChartView as LwcDriverView

    if isinstance(view, LwcDriverView):
        if tz_mode is None:
            return view
        first = (view.interaction_ops or [{}])[0]
        if (first.get("op") == "set_timezone"
                and first.get("mode") == tz_mode):
            return view
        view.deleteLater()
    else:
        view.deleteLater()
    return LwcDriverView(tz_offset=tz_offset, editable=editable,
                         tz_mode=tz_mode)


def derived_toolbar_content_height(toolbar: QWidget) -> int:
    """Derive the toolbar content-row height (px) from its own children.

    D61 follow-up: the row must fit the tallest control, whatever font family
    the theme's fallback resolves to. Returns the max child ``sizeHint`` height
    plus the layout's top/bottom margins, floored at ``TOOLBAR_CONTENT_HEIGHT``
    so a short-metric platform keeps the established single-row baseline (and
    the D19/D20 fixed-height invariants). Never shrinks below the baseline.
    """
    layout = toolbar.layout()
    if layout is None:
        return TOOLBAR_CONTENT_HEIGHT
    margins = layout.contentsMargins()
    tallest = 0
    for index in range(layout.count()):
        widget = layout.itemAt(index).widget()
        if widget is not None:
            tallest = max(tallest, widget.sizeHint().height())
    return max(TOOLBAR_CONTENT_HEIGHT, tallest + margins.top() + margins.bottom())


def _toolbar_caption(text: str) -> QLabel:
    """Build a static toolbar caption that keeps room for its full text.

    S-P22-1 (D61): a stock ``QLabel`` is ``Preferred`` horizontally, so when
    the toolbar content wants more width than the ``ToolbarScroll`` content
    widget was sized for (font/fallback-metric drift after sizing, runtime
    text growth elsewhere), the box layout squeezes the captions first and
    ``Symbol:`` clips down toward ``SY``. ``Minimum`` makes the full-text
    width the floor instead — the excess goes to the D19 scroll wrapper
    (the unchanged overflow mechanism), never to squeezing captions. Text,
    font and style are unchanged.
    """
    label = QLabel(text)
    label.setSizePolicy(QSizePolicy.Policy.Minimum,
                        QSizePolicy.Policy.Preferred)
    return label


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("NDThinkChart — read-only market data")
        self.resize(1400, 900)
        # D28.5: once set, IBKR/timer slots early-return so teardown never
        # touches cleared widgets.
        self._closing: bool = False
        self._reader_thread: threading.Thread | None = None

        # ── Toolbar ───────────────────────────────────────────────────────────
        toolbar = QWidget()
        toolbar.setObjectName("MainToolbar")
        # Height is derived from the finished content row below (D61 follow-up)
        # instead of a fixed 36 px cap that clipped taller fallback metrics.
        # The base look is scoped with the #MainToolbar selector so it composes
        # with the VIS-D21.2 shared stylesheet below into one parseable sheet
        # (a bare declaration list fails to parse once further rules are added).
        # The font is re-declared here too: with a widget-local stylesheet Qt
        # resolves this subtree against it, so the app-level `*` rule in
        # config/theme.qss (Inter 11px) did not reach the toolbar controls --
        # observed: they rendered the 9pt Qt default instead of the theme font.
        toolbar.setStyleSheet(
            "#MainToolbar { background: #101218; border-bottom: 1px solid #232938;"
            ' font-family: "Inter", "Segoe UI", sans-serif; font-size: 11px; }'
        )
        # D21.7 / VIS-D21.2: give active/selected toolbar buttons a persistent,
        # clearly visible highlight. The shared stylesheet is objectName-keyed
        # (#MainToolbar) and covers both the checkable toggles (:checked) and the
        # popup buttons driven by set_button_active ([active="true"]), so it keeps
        # working at any scroll position inside the D19 ToolbarScroll wrapper.
        apply_toolbar_stylesheet(toolbar)
        tb_layout = QHBoxLayout(toolbar)
        tb_layout.setContentsMargins(8, 0, 8, 0)
        tb_layout.setSpacing(6)

        self.symbol_input = QLineEdit()
        self.symbol_input.setPlaceholderText("Symbol (e.g. AAPL)")
        self.symbol_input.setFixedWidth(120)
        self.symbol_input.returnPressed.connect(self.load_chart)

        self.tf_combo = QComboBox()
        self.tf_combo.addItems(list(TIMEFRAME_CONFIG.keys()))
        self.tf_combo.setCurrentText("5 mins")
        self.tf_combo.setFixedWidth(90)

        self.load_btn = QPushButton("Load Chart")
        self.load_btn.setEnabled(False)
        # ESC-033: QPushButton.clicked emits clicked(bool checked=False); binding
        # that bool to load_chart's first parameter (``symbol``) made the button
        # call ``False.strip()``. Decouple the bool-emitting signal from the
        # D28.2 parameterised method (whose signature stays frozen for the
        # explicit-value callers: pop-outs, the alarm monitor, tests).
        self.load_btn.clicked.connect(lambda: self.load_chart())

        # Chart-mode selector
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["Candles", "Hollow", "Heikin-Ashi", "Line", "Area"])
        self.mode_combo.setFixedWidth(110)
        self.mode_combo.currentTextChanged.connect(self._on_mode_changed)

        # Studies button
        self.studies_btn = QPushButton("Studies…")
        self.studies_btn.clicked.connect(self._open_studies_dialog)

        self.alarms_btn = QPushButton("Alarms (0)")
        self.alarms_btn.clicked.connect(self._open_alarm_dialog)

        self.alarm_mode_btn = QPushButton("Alarm Mode")
        self.alarm_mode_btn.setCheckable(True)
        self.alarm_mode_btn.toggled.connect(self._on_alarm_mode_toggled)

        self.sound_btn = QPushButton("Sound")
        self.sound_btn.setFixedWidth(56)
        self.sound_btn.setCheckable(True)
        self.sound_btn.setChecked(True)
        self.sound_btn.setToolTip("Alert sounds")
        self.sound_btn.toggled.connect(self._on_sound_toggled)

        # Extended Hours toggle. D21.3: the label reflects the state — "Ext Hours"
        # when ON (extended/pre/post-market) and "RTH" when OFF (regular trading
        # hours). The 80px fixed width fits both labels.
        self.ext_hours_btn = QPushButton("Ext Hours")
        self.ext_hours_btn.setCheckable(True)
        self.ext_hours_btn.setChecked(True)  # Default to extended hours
        self.ext_hours_btn.setToolTip("Include pre/post-market data")
        self.ext_hours_btn.setFixedWidth(80)
        self.ext_hours_btn.setText(
            self._ext_hours_label(self.ext_hours_btn.isChecked())
        )
        self.ext_hours_btn.toggled.connect(self._on_ext_hours_toggled)

        # Timezone selector
        self.tz_combo = QComboBox()
        self.tz_combo.addItems(list(TIMEZONE_MODES))
        # S-P22-2: restore the persisted choice before the signal is
        # connected (no fan-out during construction — the main view is
        # built with the restored offset below).
        self.tz_combo.setCurrentText(read_persisted_timezone())
        self.tz_combo.setFixedWidth(110)
        self.tz_combo.setToolTip("Chart x-axis timezone")
        self.tz_combo.currentTextChanged.connect(self._on_tz_changed)

        # Drawing tools
        self.draw_combo = QComboBox()
        self.draw_combo.addItems(["Cursor", "Trendline", "Horizontal", "Zone", "Fibonacci", "Measure"])
        self.draw_combo.setFixedWidth(110)
        self.draw_combo.currentTextChanged.connect(self._on_draw_tool_changed)

        self.draw_set_combo = QComboBox()
        self.draw_set_combo.setFixedWidth(140)
        self.draw_set_combo.currentIndexChanged.connect(self._on_active_draw_group_changed)

        self.draw_sets_btn = QPushButton("Sets…")
        self.draw_sets_btn.clicked.connect(self._open_drawing_groups_dialog)

        self.draw_delete_btn = QPushButton("Del")
        self.draw_delete_btn.setFixedWidth(38)
        self.draw_delete_btn.setEnabled(False)
        self.draw_delete_btn.clicked.connect(self._delete_selected_drawing)

        self.conn_badge = QLabel("● Connecting")
        self.conn_badge.setStyleSheet("color: #fbbf24;")
        # D27.4: persistent (non-transient) RT stream-health indicator.
        self.stream_badge = QLabel("○ Stream")
        self.stream_badge.setStyleSheet("color: #9ca3af;")

        tb_layout.addWidget(_toolbar_caption("Symbol:"))
        tb_layout.addWidget(self.symbol_input)
        tb_layout.addWidget(_toolbar_caption("TF:"))
        tb_layout.addWidget(self.tf_combo)
        tb_layout.addWidget(self.load_btn)
        tb_layout.addWidget(_toolbar_caption("|"))
        tb_layout.addWidget(_toolbar_caption("Mode:"))
        tb_layout.addWidget(self.mode_combo)
        # D24: pop-out button (Ctrl/Cmd+P). Snapshots the current symbol /
        # timeframe / mode / ext-hours into a read-only pop-out window.
        self.popout_btn = QPushButton("Pop out")
        self.popout_btn.setToolTip(
            f"Open a read-only pop-out chart (Ctrl/Cmd+P, max {settings.MAX_POPOUTS})"
        )
        self.popout_btn.clicked.connect(self._open_popout)
        tb_layout.addWidget(self.popout_btn)
        tb_layout.addWidget(self.studies_btn)
        tb_layout.addWidget(self.alarms_btn)
        tb_layout.addWidget(self.alarm_mode_btn)
        tb_layout.addWidget(self.sound_btn)
        tb_layout.addWidget(self.ext_hours_btn)
        tb_layout.addWidget(self.tz_combo)
        tb_layout.addWidget(_toolbar_caption("|"))
        tb_layout.addWidget(_toolbar_caption("Draw:"))
        tb_layout.addWidget(self.draw_combo)
        tb_layout.addWidget(self.draw_set_combo)
        tb_layout.addWidget(self.draw_sets_btn)
        tb_layout.addWidget(self.draw_delete_btn)
        tb_layout.addStretch()
        tb_layout.addWidget(self.stream_badge)
        tb_layout.addWidget(self.conn_badge)
        # D61 follow-up: the row's height comes from the children that were just
        # built (tallest sizeHint + vertical margins), floored at the 36 px
        # single-row baseline. This is the height the scroll viewport and the
        # wrapper below use, so no control can be clipped by a short constant.
        toolbar_row_height = derived_toolbar_content_height(toolbar)
        toolbar.setFixedHeight(toolbar_row_height)

        # ── Central chart area ────────────────────────────────────────────────
        # Dynamic Eastern offset (DST-aware): EDT=14400, EST=18000.
        # S-P22-2: the restored toggle choice seeds the construction offset
        # (UTC starts at 0); live flips re-derive it in _on_tz_changed.
        if self.tz_combo.currentText() == "UTC":
            self._tz_offset = 0
        else:
            self._tz_offset = _eastern_offset()
        # Q-81: carry the restored label itself into the view, not just the
        # numeric offset. The driver seeds it as the FIRST interaction op, so
        # the page's first painted frame is already in the restored zone.
        self._tz_mode = self.tz_combo.currentText()
        self.chart_panel = build_main_chart_view(
            tz_offset=self._tz_offset, editable=True, tz_mode=self._tz_mode
        )
        # The LWC driver renders through its own offline host, created lazily
        # exactly as a pop-out does in ``attach``. Engine-less CI has no
        # Chromium: ``ensure_host`` raises, the view still syncs through its
        # bridge, and window start-up never depends on the host existing.
        #
        # ESC-070: start-up stays non-fatal, but a host that cannot start is
        # now VISIBLE — full traceback in the log, an explicit flag, and a
        # status-bar message once the bar exists below. Before this, a failed
        # engine left a blank canvas byte-identical to an empty chart.
        self.chart_engine_failed = False
        self._chart_engine_host = None
        _ensure_host = getattr(self.chart_panel, "ensure_host", None)
        if callable(_ensure_host):
            try:
                self._chart_engine_host = _ensure_host()
            except Exception:
                self.chart_engine_failed = True
                self._chart_engine_host = None
                _LOG.exception(
                    "Chart engine %r could not start — the chart will stay "
                    "blank.",
                    getattr(self.chart_panel, "ENGINE_NAME", "unknown"),
                )
        # D19 Phase 1: keep the toolbar inside the central widget but stop its
        # ~1716px minimumSizeHint from pinning the central widget. A frameless
        # horizontal QScrollArea holds the full-natural-width toolbar so it stays
        # a single row and scrolls horizontally when the window is too narrow to
        # show every control at once. Its height is DERIVED (D20): the content
        # row height (itself derived from the children, D61 follow-up) plus the
        # horizontal scrollbar's own height, so the scrollbar gets a reserved
        # lane below the content and never covers the label descenders.
        toolbar_scroll = QScrollArea()
        toolbar_scroll.setObjectName("ToolbarScroll")
        toolbar_scroll.setFrameShape(QFrame.Shape.NoFrame)
        toolbar_scroll.setWidgetResizable(False)
        toolbar_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        toolbar_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        toolbar_scroll.setFixedHeight(
            toolbar_row_height
            + toolbar_scroll.horizontalScrollBar().sizeHint().height()
        )
        toolbar_scroll.setWidget(toolbar)
        # Q-66: QScrollArea can scroll itself to keep a focused child visible
        # during the early layout pass (the viewport is still tiny before the
        # deferred dock restore) and nothing used to reset the offset, so the
        # window opened a few px in with "Sy" of "Symbol:" hidden. Track only
        # *deliberate* user scrolling (slider drags, scrollbar commands, wheel)
        # and force the bar back to its left edge on the deferred/resize/clamp
        # paths until then — see ``_reset_toolbar_scroll_if_untouched``.
        self.toolbar_scroll = toolbar_scroll
        self._toolbar_user_scrolled = False
        _toolbar_hbar = toolbar_scroll.horizontalScrollBar()
        _toolbar_hbar.sliderPressed.connect(self._mark_toolbar_user_scrolled)
        _toolbar_hbar.actionTriggered.connect(self._mark_toolbar_user_scrolled)
        self._toolbar_viewport = toolbar_scroll.viewport()
        self._toolbar_viewport.installEventFilter(self)

        central = QWidget()
        vbox = QVBoxLayout(central)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)
        vbox.addWidget(toolbar_scroll)
        vbox.addWidget(self.chart_panel)
        self.setCentralWidget(central)

        # ── Watchlist dock ────────────────────────────────────────────────────
        # D21.11: exactly one "Watchlist" label. The duplicate ``QDockWidget``
        # title is deleted (empty window title) and the in-panel header strip —
        # whose label is a ``DiagonalStrikeButton`` — becomes the dock's
        # title-bar widget via ``setTitleBarWidget``. Because the header strip is
        # the title bar, it survives the body collapsing; Qt forwards title-bar
        # events so dock drag/float is preserved.
        self.watchlist_panel = WatchlistPanel()
        self.watchlist_dock = QDockWidget(self)
        self.watchlist_dock.setObjectName("Watchlist")
        self.watchlist_dock.setWindowTitle("")
        self.watchlist_dock.setWidget(self.watchlist_panel)
        self.watchlist_dock.setTitleBarWidget(self.watchlist_panel.header_bar)
        self.watchlist_dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable |
            QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        self.watchlist_panel.setMinimumWidth(WATCHLIST_MIN_WIDTH)
        # D22 Phase 4: the add affordance is gated on a live IBKR connection.
        # Starts disconnected, so the '+' button / "Add symbol…" action are
        # disabled until ``_on_connected`` flips them on.
        self._ibkr_connected = False
        # D40: True while TWS is gone (nightly close) and monitoring is
        # paused — the connection badge shows the paused state instead
        # of Paper/Live/Disconnected. Set in _on_disconnected on a
        # TWS-gone classification, cleared in _on_connected.
        self._tws_paused = False
        self.watchlist_panel.set_add_enabled(False)
        # D39.1: search starts disabled; enabled on connect.
        self.watchlist_panel.set_search_enabled(False)
        # D22-08: in-flight add requests, keyed by the ContractLookupService
        # reqId. ``ContractLookupService`` drops its own pending entry before it
        # emits, and cancels silently on a disconnect, so the window keeps this
        # map to correlate a resolution *and* to reject a mid-flight add on a
        # transport drop (AC-D22.8.4).
        self._pending_watchlist_add: dict[int, str] = {}
        # S-P20-3: in-flight Q99 probe-first requests, keyed by reqId, each
        # holding (symbol, timeframe, extended_hours) for the deferred load.
        # Unknown symbols resolve (or refuse) before any prime/wave/realtime
        # leg issues — exactly one probe reqId per unknown load.
        self._pending_probes: dict[int, tuple[str, str, bool]] = {}
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.watchlist_dock)
        # D17 Phase 2: live clamp plumbing. ``_apply_dock_widths`` is the single
        # shared entry point that reads the *chart area* (central widget width)
        # and re-clamps the watchlist width; it is driven by the dock-area
        # splitter hook (or the event-filter fallback), the two-directional
        # ``resizeEvent`` and the deferred normalize. See ``_apply_dock_widths``.
        self._settings = QSettings("NDThinkChart", "NDThinkChart")
        self._applying_dock_widths = False       # re-entrancy guard
        self._dock_clamp_scheduled = False       # deferred clamp coalescing
        self._dock_splitter = None               # acquired defensively after show
        # Restore persisted width (clamped for the current chart area). During
        # construction the central widget is not yet laid out, so this is a
        # provisional clamp; the *raw persisted request* is remembered and
        # re-applied by ``_deferred_dock_setup`` once the real chart area exists
        # (AC-D17.4: restore as the persisted value clamped to the current cap).
        self._persisted_watchlist_width = self._read_persisted_width()
        self._watchlist_width = load_watchlist_width(
            self._settings, self._chart_area_width()
        )
        self.resizeDocks([self.watchlist_dock], [self._watchlist_width], Qt.Orientation.Horizontal)
        # D17 Phase 2: enforce the cap *during* the drag. The dock-area's
        # internal QSplitter is not reachable through PyQt6's public API, so the
        # event-filter fallback (per the architecture risk row) is installed on
        # the dock; a deferred attempt to acquire the real splitter runs after
        # show() and, if successful, connects its ``splitterMoved`` signal.
        self.watchlist_dock.installEventFilter(self)
        QTimer.singleShot(0, self._deferred_dock_setup)
        # D14: double-click a row loads the chart
        self.watchlist_panel.row_double_clicked.connect(self._on_watchlist_row_double_clicked)
        # D22 Phase 4: the panel's add/remove intents are decided by the window
        # (gate -> duplicate guard -> bounded live lookup on add; subscription
        # cancel + persist on remove).
        self.watchlist_panel.symbol_add_requested.connect(
            self._on_watchlist_symbol_add_requested
        )
        self.watchlist_panel.symbol_remove_requested.connect(
            self._on_watchlist_symbol_remove_requested
        )
        # D44: the collapse transition. When the body collapses/expands the
        # window swaps the dock's title-bar widget, relaxes/restores the
        # minimum widths and re-applies the dock widths — the
        # ``_sync_right_dock_collapse`` sequence. See
        # ``_on_watchlist_collapsed_changed``.
        self.watchlist_panel.collapsed_changed.connect(
            self._on_watchlist_collapsed_changed
        )

        # ── Single right dock: Option Spreads (D65 / S-P23-1) ───────────────
        # The Active Trader panel, the two-section container and the depth
        # machinery are gone: the right region is ONE ``QDockWidget`` hosting the
        # Option Spreads panel directly. Its title **and** objectName are
        # ``"Option Spreads"`` — the region's stable lookup handle — and its
        # title-bar widget IS the panel's ``header_button``, so exactly one
        # header is visible and it is the hide/show toggle
        # (AC-D65.1 / AC-D21.13.1).
        self.option_spreads_panel = OptionSpreadsPanel()
        self.right_dock = QDockWidget("Option Spreads", self)
        self.right_dock.setObjectName("Option Spreads")
        self.right_dock.setWidget(self.option_spreads_panel)
        self.right_dock.setTitleBarWidget(self.option_spreads_panel.header_button)
        self.right_dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable |
            QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        # D18 Phase 4: pin the region's minimum to the shared constant so
        # ``_apply_dock_widths`` can shrink it exactly to RIGHT_DOCK_MIN_WIDTH
        # and the panel's bounded content cannot raise it (AC-D18.4/AC-D18.6).
        self.right_dock.setMinimumWidth(RIGHT_DOCK_MIN_WIDTH)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.right_dock)
        # D18 Phase 4: in-memory-only right-region width. Never persisted — no new
        # QSettings key (AC-D18.7 / A36), matching D10's volume-toggle precedent.
        self._right_dock_width = RIGHT_DOCK_MIN_WIDTH
        # D65/S-P23-16: the panel's preferred width is a *remembered launch
        # request* (in-memory only, never persisted — the D17.4 analogue).
        # ``_deferred_dock_setup`` clamps it through ``plan_dock_widths`` once,
        # against the real chart area, and ``_right_dock_width`` keeps tracking
        # the live dock width from then on (AC-D65.9).
        self._right_launch_width = OptionSpreadsPanel.PREFERRED_WIDTH
        # True until the first post-show clamp consumes the launch request: the
        # region's own ``visibilityChanged`` clamp reads the dock's pre-resize
        # width, so while the request is pending every ``None`` right-request
        # means "the remembered launch width", never that stale reading. After
        # it is consumed, applies track the live dock width again (so a user
        # drag is never undone) and nothing is ever persisted (AC-D65.9).
        self._right_launch_pending = True
        # D21.13/S6: the retained panel's hide/show state. With one section the
        # collapsed state IS the region-collapse state and the collapsed strip is
        # that single button.
        self._right_region_collapsed = False
        self._right_dock_collapsed_min_width = (
            self._compute_right_dock_collapsed_min_width()
        )
        self.option_spreads_panel.header_button.toggled.connect(
            self._on_right_panel_toggled
        )
        # The right region participates in the shared clamp via resizeEvent and a
        # second event filter (the watchlist filter above is D17-only).
        self.right_dock.installEventFilter(self)
        # Hide/show re-applies the clamp: with the region hidden the watchlist
        # regains its own cap (D17 behaviour restored); with it shown the B3
        # cross-clamp governs again. This is what keeps D17's watchlist-cap
        # assertions true whenever the right region is not participating.
        self.right_dock.visibilityChanged.connect(
            self._on_right_dock_visibility_changed
        )

        # ── Status bar ────────────────────────────────────────────────────────
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        # P14-W1 (S-P14-1): persistent backfill-state indicator. A permanent
        # widget lives outside the transient showMessage slot by Qt
        # construction, so unrelated showMessage traffic can neither clear
        # nor overwrite it. The indicator is never a showMessage caller.
        self._backfill_indicator = QLabel("Backfill: idle")
        self._backfill_indicator.setObjectName("backfill_indicator")
        self.status_bar.addPermanentWidget(self._backfill_indicator)
        self._backfill_wave_start: float | None = None
        self._backfill_state: dict | None = None
        # P15-W3 (S-P15-3): expiry-miss latch for the D53 surfacing. Set
        # once when the T0+10 s expiry fires on a still-incomplete wave
        # (spans still missing), cleared only with the indicator on the
        # unchanged terminal paths. While latched, set_backfill_state
        # renders the explicit partial marker; a wave complete by the
        # bound never latches, so the idle/active wording is untouched.
        self._backfill_expiry_missed: bool = False
        # P17-T4 (S-P17-6): retry latch for the D53 surfacing. Set once when
        # a refresh observes a retried plan still in flight (a silence or
        # 162 re-issue — both record the plan in the shared _retried_plans
        # allowance), cleared only with the indicator on the unchanged
        # terminal paths. While latched, set_backfill_state renders the
        # explicit retry marker; a wave with no retry never latches, so the
        # first-issue wording is untouched.
        self._backfill_retry_in_flight: bool = False
        self._backfill_retry_req_ids: list[int] = []
        # P26/D72 (A227/DG130): parked marker for the D53 surfacing. Derived
        # on every refresh from session state (``_wave_parked`` with nothing
        # in flight), never latched by a caller, and cleared with the other
        # latches on the unchanged terminal paths. A resuming load leaves the
        # state by construction, so the indicator cannot disagree.
        self._backfill_parked: bool = False
        # P19-T1 (S-P19-1): last settled-viewport trigger verdict
        # (``{"oldest_visible_ts", "following", "fire"}``). Decision only —
        # issuance belongs to P19-2.
        self._last_prefetch_decision: dict | None = None
        # P15-W1 (S-P15-1): single-shot T0+10 s expiry verdict. Armed once
        # per wave at raise, disarmed on every terminal path (clear below).
        # Fires _on_backfill_expiry exactly once per wave.
        self._backfill_expiry_timer = QTimer(self)
        self._backfill_expiry_timer.setSingleShot(True)
        self._backfill_expiry_timer.timeout.connect(self._on_backfill_expiry)
        if self.chart_engine_failed:
            # ESC-070: the blank chart says why, instead of looking empty.
            self.status_bar.showMessage(
                chart_engine_failure_message(
                    getattr(self.chart_panel, "ENGINE_NAME", "unknown")
                ),
                0,
            )
        else:
            self.status_bar.showMessage("Connecting to IBKR…")

        # ── IBKR client ───────────────────────────────────────────────────────
        self.ib_client = IBApiClient()
        self.md_manager = MarketDataManager(self.ib_client)
        self.rt_manager = RealtimeBarsManager(self.ib_client)
        self.sub_manager = SubscriptionManager()
        # P26/D71: the replay retires every line it supersedes through the
        # owning manager's own cancel path — one resolver per replayed tag,
        # installed once so SubscriptionManager.subscribe stays frozen.
        self.sub_manager.set_cancel_hook(
            RT_BARS, self._retire_rt_subscription
        )
        self.sub_manager.set_cancel_hook(
            OPTION_LEGS, self._retire_option_subscription
        )
        # P31/D107: the tick line is the third replayed tag with its own
        # retire resolver, so a reconnect cancels the line it supersedes.
        self.sub_manager.set_cancel_hook(
            S0_TICKS, self._retire_tick_subscription
        )
        # P26/D71: the replay deferral's epoch. A newer replay (or a
        # disconnect) supersedes a pending QTimer callback instead of
        # letting two passes stack and double-subscribe live lines.
        self._replay_serial: int = 0

        # D22 Phase 4: bounded, exactly-once contract-details lookup correlation.
        # The service owns the pending-request map and emits ``lookup_finished``
        # once per add request; the window's validation-result slot (completed in
        # D22-08) consumes it. It is cancelled on disconnect so no stale result
        # can resolve an add after a transport drop.
        self._contract_lookup = ContractLookupService(
            self.md_manager, self.ib_client.bridge
        )
        self._contract_lookup.lookup_finished.connect(
            self._on_contract_lookup_finished
        )

        # D39.1: debounced symbol search (watchlist header box).
        from services.symbol_search import SymbolSearchService

        self._symbol_search = SymbolSearchService(
            self.md_manager, self.ib_client.bridge
        )
        self._symbol_search.search_finished.connect(
            self._on_search_finished
        )
        self.watchlist_panel.search_text_changed.connect(
            self._symbol_search.type_ahead
        )
        self.watchlist_panel.search_sample_selected.connect(
            self._on_search_sample_selected
        )
        # Search-result contract resolution reuses the bounded D22 lookup;
        # results are keyed separately from watchlist adds.
        self._pending_search_select: dict[int, object] = {}

        # Inject md_manager into watchlist
        self.watchlist_panel.set_market_data_manager(self.md_manager)
        # D27.3: the panel type-tags its live subs for the reconnect replay.
        self.watchlist_panel.set_subscription_manager(self.sub_manager)

        # Drawing overlay wiring — through the seam: the default engine's
        # controller proxies wrap its Qt overlay, and the LWC driver exposes
        # its session-facing surface (signals that engine does not carry are
        # simply absent, so wiring degrades quietly instead of raising).
        drawing = self._view_signal_source("drawing_controller", "drawing_overlay")
        if drawing is not None:
            for signal_name, slot in (
                ("created", self._on_drawing_created),
                ("updated", self._on_drawing_updated),
                ("deleted", self._on_drawing_deleted),
                ("selection_changed", self._on_drawing_selection_changed),
                # ESC-017: when the router clears the drawing tool (TR-4
                # zoom-cancels-draw, TR-17 symbol change) the overlay emits
                # mode_changed("cursor"); mirror it into the toolbar combo so
                # it never goes stale.
                ("mode_changed", self._on_drawing_tool_mode_changed),
            ):
                self._connect_view_signal(drawing, signal_name, slot)

        # AC-D3.9: the magnifier is refused while alarm placement is armed.
        zoom_refused = getattr(self.chart_panel, "zoom_refused", None)
        if zoom_refused is not None:
            zoom_refused.connect(
                lambda: self.status_bar.showMessage(
                    "Finish or cancel alarm placement before zooming", 4000
                )
            )

        # P19-T1 (S-P19-1): settled-viewport prefetch trigger fan-out. The
        # view resolves each stored settled report to its oldest visible bar
        # and emits it here; the host evaluates the fire/silent decision
        # (no issuance — P19-2). Views without the signal (other engines)
        # simply never trigger.
        _settled = getattr(self.chart_panel, "viewport_settled", None)
        if _settled is not None:
            try:
                _settled.connect(self._on_viewport_settled)
            except (AttributeError, TypeError, RuntimeError):
                pass

        # Alarm overlay wiring — same seam rule as drawings.
        aov = self._view_signal_source("alarm_controller", "alarm_overlay")
        if aov is not None:
            for signal_name, slot in (
                ("create_requested", self._on_alarm_create_requested),
                ("moved", self._on_alarm_moved),
                ("mute_toggled", self._on_alarm_mute_toggled),
                ("rearm_requested", self._on_alarm_rearm_requested),
                ("delete_requested", self._on_alarm_delete_requested),
            ):
                self._connect_view_signal(aov, signal_name, slot)

        # Alert sounds + transient toast
        self.sound_service = SoundService(enabled=True)
        self.sound_service.warm()
        # D28.2: toast is parented to the window, not the chart panel — alarm
        # triggers for background symbols must toast from the main window.
        self.toast = Toast(self)

        # Bridge signal wiring
        b = self.ib_client.bridge
        b.connected.connect(self._on_connected)
        b.disconnected.connect(self._on_disconnected)
        b.error_msg.connect(self._on_error)
        b.historical_bar.connect(self._on_historical_bar)
        b.historical_data_end.connect(self._on_historical_data_end)
        b.tick_price.connect(self.watchlist_panel.on_tick_price)
        b.tick_size.connect(self.watchlist_panel.on_tick_size)
        # D41: the session tick handlers were removed then. P31 (D105/D108)
        # adds ONE session relay beside the watchlist's own slot — Qt fans
        # out to both, exactly as the option spot line does below. tick_size
        # still reaches the watchlist only (a tick never carries volume).
        b.tick_price.connect(self._on_session_tick_price)
        b.realtime_bar.connect(self._on_realtime_bar)

        # ── D65 option-spread wiring (S-P23-9…S-P23-11, S-P23-17/-18) ───────
        # AC-D65.1: a restart launches OFF at Target 1.00. The panel shell's own
        # construction default is ON; the window flips it here *without* a
        # toggle_clicked emission (set_toggle_state never echoes).
        self.option_spreads_panel.set_toggle_state(False)
        self.option_spreads_panel.set_target_value(1.00)
        self.option_spreads_panel.set_status("")
        self.option_spreads_panel.set_empty_state(OPTION_EMPTY_TEXT)
        # The pure engine owns every decision; the window only applies its plan.
        self._option_engine = SpreadEngine()
        self._option_active = False
        self._option_cutoff = False
        self._option_expiry = ""
        # reqId ⇄ leg routing, and the leg → reqId mirror (line identity).
        self._option_req_ids: dict[int, LegKey] = {}
        self._option_leg_req: dict[LegKey, int] = {}
        self._option_leg_quotes: dict[LegKey, dict] = {}
        # The one dedicated SPX spot line (AC-D65.15 tier 3b).
        self._option_spot_req_id: int | None = None
        # Chain discovery: the bounded lookup's reqId and the sec-def request.
        self._option_chain_lookup_id: int | None = None
        self._option_chain_req_id: int | None = None
        self._option_chain_params: list = []
        # Q-74: True once chain discovery has failed. The 1 s evaluation keeps
        # turning, and its "no series yet" read must never be relabelled as the
        # factual "No 0DTE expiry today" claim after an error.
        self._option_chain_error: bool = False
        # Chain-discovery reqIds are option-owned: their errors never reach the
        # generic ``Error [code]`` status line.
        self._option_quiet_ids: set[int] = set()
        # Turn state: the last latched message, the empty-state text, the seed
        # transition flag and the coalescing gate.
        self._option_status: str | None = None
        self._option_empty_text: str | None = None
        self._option_seed_was_active = False
        self._option_refresh_pending = False
        self._option_refresh_count = 0
        # AC-D65.14: the 1 s cadence evaluation — the ladder's only mover.
        self._option_eval_timer = QTimer(self)
        self._option_eval_timer.setInterval(OPTION_EVAL_INTERVAL_MS)
        self._option_eval_timer.timeout.connect(self._on_option_eval_timeout)
        # Panel → engine decisions.
        self.option_spreads_panel.toggle_clicked.connect(
            self._on_option_toggle_clicked
        )
        self.option_spreads_panel.target_committed.connect(
            self._on_option_target_committed
        )
        # Chain discovery, per-leg quotes/greeks (strictly additive signals).
        b.option_params.connect(self._on_option_params)
        b.option_params_end.connect(self._on_option_params_end)
        b.option_computation.connect(self._on_option_computation)
        # The watchlist keeps its own tick_price slot; Qt fans out to both.
        b.tick_price.connect(self._on_option_tick_price)

        # State
        # D28.2: per-symbol sessions. Chart data-plane state (_rt_req_id,
        # _aggregator, _current_alarms, _last_chart_price, _rt_seen,
        # _stream_health) lives on TickerSession now; the properties below
        # delegate to the primary session for the current symbol.
        self._sessions: dict[str, TickerSession] = {}
        self._req_to_session: dict[int, TickerSession] = {}
        # P31 (D107): tick reqIds are routed here, deliberately NOT through
        # ``_req_to_session`` — the bar/historical error semantics of that
        # table must stay untouched (a tick error is silence, S-P31-7).
        self._tick_req_to_session: dict[int, TickerSession] = {}
        # P7-W1 (S-P7-2): cancel-tagged history reqIds whose session has
        # been torn down (popped from _sessions). Live sessions carry their
        # own tags; this set keeps teardown from erasing them — a 162 for
        # any of these is still a superseded ack (debug, no status bar).
        # P26/D74: the merged tags live in a bounded window of the last two
        # teardown batches; _superseded_history_reqs stays the flattened
        # union (same name, same read) so nothing downstream changes.
        self._superseded_history_windows: list[set[int]] = []
        self._superseded_history_reqs: set[int] = set()
        self._primary_session: TickerSession | None = None
        # P33 (D112/D117/S-P33-9): the ONE acquisition latch for the main
        # chart's realtime hold. Set only where ``ensure_rt_subscribed()``
        # returned (the subscribe succeeded); cleared only where that hold is
        # released. It is the pop-out's ``_hold_acquired`` model applied to
        # the window: the switch/close release consults it, so a load that
        # exited on a no-hold path never releases another owner's line, and a
        # same-tenure reload neither re-attaches nor adds a hold.
        self._rt_hold_acquired: bool = False
        # D24: open pop-out windows (capped at MAX_POPOUTS).
        self._popouts: list = []
        # D25: headless alarm monitor (wired to the session registry).
        from services.alarm_monitor import AlarmMonitor

        self.alarm_monitor = AlarmMonitor(self)
        # D39: shared volume baseline (one per app — sessions share nothing
        # across tapes because the key already holds the resolved contract).
        from services.volume_baseline import VolumeBaselineService

        self.volume_baseline = VolumeBaselineService()
        self._current_symbol: str = ""
        self._current_tf: str = "5 mins"
        # D27.9: in-flight aggregator-priming request (trailing 5-sec bars
        # for the current partial period). The live feed attaches only after
        # D28.2: priming + history-wave state lives on TickerSession now.
        # The properties below delegate to the current symbol's session for
        # test compatibility.
        # D28.2: studies config lives on TickerSession (_current_studies facade
        # below delegates to the current symbol's session).
        # D27.4: RT retry timer. The StreamHealth object itself lives on the
        # TickerSession now (self._stream_health delegates to the primary
        # session); this timer stays window-level.
        self._rt_retry_timer = QTimer(self)
        self._rt_retry_timer.setSingleShot(True)
        self._rt_retry_timer.timeout.connect(self._retry_rt_subscribe)
        self._active_draw_group_id: int | None = None

        # D24: Ctrl/Cmd+P opens a pop-out of the current chart.
        popout_shortcut = QShortcut(QKeySequence("Ctrl+P"), self)
        popout_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        popout_shortcut.activated.connect(self._open_popout)

        # Start connection
        self.ib_client.connect(settings.IBKR_HOST, settings.IBKR_PORT, settings.IBKR_CLIENT_ID)
        # D28.5: keep a handle so closeEvent can join the reader thread.
        self._reader_thread = threading.Thread(
            target=self.ib_client.run, daemon=True, name="ibkr-reader")
        self._reader_thread.start()

    # ── Engine seam helpers (D47 / Q-10) ─────────────────────────────────────

    def _view_signal_source(self, controller_name: str, overlay_name: str):
        """Signal source for one overlay: the seam controller, else the view.

        The default engine exposes ``drawing_controller`` / ``alarm_controller``
        proxies over its Qt overlays. The LWC driver exposes its session-facing
        ``drawing_overlay`` surface instead and carries no alarm overlay; a
        missing source returns ``None`` so start-up never raises on an engine
        that does not have that surface.
        """
        controller = getattr(self.chart_panel, controller_name, None)
        if controller is not None:
            return controller
        return getattr(self.chart_panel, overlay_name, None)

    @staticmethod
    def _connect_view_signal(source, name: str, slot) -> bool:
        """Connect ``source.<name>`` when present; never raise on a missing one."""
        signal = getattr(source, name, None)
        if signal is None:
            return False
        try:
            signal.connect(slot)
        except (AttributeError, TypeError, RuntimeError):
            return False
        return True

    def _chart_call(self, name: str, *args, **kwargs):
        """Call a chart-view method when the resolved engine provides it."""
        method = getattr(self.chart_panel, name, None)
        if not callable(method):
            return None
        return method(*args, **kwargs)

    def _drawing_actions(self):
        """The object carrying the default engine's drawing *methods*.

        Signals go through the seam controller; the imperative calls
        (``set_active_group`` / ``delete_selected``) live on the wrapped Qt
        overlay. The LWC driver's drawing surface is read-only fan-out, so
        those calls become no-ops there rather than raising.
        """
        controller = getattr(self.chart_panel, "drawing_controller", None)
        overlay = getattr(controller, "overlay", None)
        if overlay is not None:
            return overlay
        surface = getattr(self.chart_panel, "drawing_overlay", None)
        return surface if hasattr(surface, "set_active_group") else None

    # ── Session registry (D28.2) ──────────────────────────────────────────────

    def get_or_create_session(self, symbol: str) -> TickerSession:
        """Return the TickerSession for an uppercase symbol, creating it."""
        key = symbol.upper()
        if not key:
            raise ValueError("get_or_create_session requires a symbol")
        session = self._sessions.get(key)
        if session is None:
            session = TickerSession(key, self)
            # P25 (S-P25-1/S-P25-3): late-bound clock for period-base
            # adoption and the partial flag — wired before any set_bars path.
            session._wall_now = lambda: self._now_ts()
            # DEC-1: alarm triggers are window-global. The main window
            # toasts + sounds for ANY session's alarms (even when the main
            # chart shows another ticker); only the badge is primary-only.
            session.alarm_triggered.connect(self._on_session_alarm_triggered)
            self._sessions[key] = session
        return session

    def _register_req_id(self, req_id: int, session: TickerSession) -> None:
        """Maintain the reqId → TickerSession routing table (subscribe time)."""
        self._req_to_session[req_id] = session

    def _unregister_req_id(self, req_id: int) -> None:
        self._req_to_session.pop(req_id, None)

    def _register_tick_req_id(self, req_id: int, session: TickerSession) -> None:
        """P31/D107: route a session's trade-tick reqId (its own table)."""
        self._tick_req_to_session[req_id] = session

    def _unregister_tick_req_id(self, req_id: int) -> None:
        self._tick_req_to_session.pop(req_id, None)

    def _retire_rt_subscription(self, req_id: int) -> None:
        """P26/D71: retire a superseded RT line (routing, then the line)."""
        try:
            self._unregister_req_id(req_id)
        except Exception:  # pragma: no cover - defensive
            _LOG.warning(
                "replay: RT routing unregister failed for %s", req_id,
                exc_info=True,
            )
        try:
            self.rt_manager.unsubscribe(req_id)
        except Exception:  # pragma: no cover - defensive
            _LOG.warning(
                "replay: RT unsubscribe failed for %s", req_id, exc_info=True
            )

    def _retire_option_subscription(self, req_id: int) -> None:
        """P26/D71: retire a superseded option/spot line (maps, then TWS)."""
        try:
            self._option_req_ids.pop(req_id, None)
        except Exception:  # pragma: no cover - defensive
            _LOG.warning(
                "replay: option map cleanup failed for %s", req_id,
                exc_info=True,
            )
        try:
            self.md_manager.cancel_mkt_data(req_id)
        except Exception:  # pragma: no cover - defensive
            _LOG.warning(
                "replay: option cancel failed for %s", req_id, exc_info=True
            )

    def _retire_tick_subscription(self, req_id: int) -> None:
        """P31/D71: retire a superseded tick line (routing, then the line)."""
        try:
            self._unregister_tick_req_id(req_id)
        except Exception:  # pragma: no cover - defensive
            _LOG.warning(
                "replay: tick routing unregister failed for %s", req_id,
                exc_info=True,
            )
        try:
            self.md_manager.cancel_mkt_data(req_id)
        except Exception:  # pragma: no cover - defensive
            _LOG.warning(
                "replay: tick cancel failed for %s", req_id, exc_info=True
            )

    def _teardown_session(self, symbol: str) -> None:
        """Drop a session whose last view detached and which is not monitored."""
        session = self._sessions.pop(symbol.upper(), None)
        if session is None:
            return
        if self._primary_session is session:
            self._primary_session = None
            # P33 (D112/D117): a torn-down primary session can no longer back
            # a held line; drop the latch with it so the next attach acquires.
            self._rt_hold_acquired = False
        # P14-T1 (S-P14-1): teardown cancels the session's wave — a live
        # indicator for that wave dies with it, exactly once. A session with
        # no wave never touches the indicator. Reads only pre-existing
        # session wave state (in-flight reqIds, queued plans).
        had_wave = (
            bool(session._history_req_ids)
            or bool(session._wave_plan_queue)
        )
        session.teardown()
        if had_wave:
            self.clear_backfill_indicator()
        # P7-W1 (S-P7-2): the session leaves the registry, but its cancel
        # tags must survive it — merged AFTER teardown, which is what
        # populates them. P26/D74: the merge keeps the last two teardown
        # batches; _superseded_history_reqs is rebuilt as their union, so the
        # window is bounded without changing the attribute readers use.
        self._superseded_history_windows.append(
            set(session._cancelled_history_req_ids)
        )
        if len(self._superseded_history_windows) > 2:
            del self._superseded_history_windows[:-2]
        self._superseded_history_reqs = set().union(
            *self._superseded_history_windows
        )
        session.deleteLater()

    def _session_for_req_id(self, req_id: int) -> TickerSession | None:
        return self._req_to_session.get(req_id)

    # ── §7 market-data line guard (37.5) ─────────────────────────────────

    def _md_line_count(self) -> int:
        """Active market-data lines (owns the §7 accounting — C37.1).

        Counts RT-bar lines, watchlist rows, and every D65 option-spread line —
        the live per-leg lines plus the single dedicated SPX spot line
        (AC-D65.15: option ≤ 16, total ≤ 17) — plus every session's trade-tick
        line (D107/A251: a live chart symbol costs two lines). The tick line is
        a first-class term, which is what makes the guard refuse it at the cap.
        """
        rt = sum(1 for s in self._sessions.values()
                 if s.rt_req_id is not None)
        tick = sum(1 for s in self._sessions.values()
                   if s.tick_req_id is not None)
        watchlist = self.watchlist_panel.active_row_count()
        option_lines = len(getattr(self, "_option_req_ids", {}) or {})
        spot_lines = 1 if getattr(self, "_option_spot_req_id", None) is not None else 0
        return rt + tick + watchlist + option_lines + spot_lines

    def _guard_md_lines(self, symbol: str, purpose: str) -> bool:
        """Warn (never silently drop) near the 100-line cap; refuse past it.

        Returns True when the subscription may proceed.
        """
        projected = self._md_line_count() + 1
        level, message = md_assess(projected, symbol, purpose)
        if level == "ok":
            return True
        self.status_bar.showMessage(message, 8000)
        return level != "exceeded"

    # ── Pop-outs (D24) ──────────────────────────────────────────────────

    def _register_popout(self, popout) -> None:
        if popout not in self._popouts:
            self._popouts.append(popout)

    def _unregister_popout(self, popout) -> None:
        if popout in self._popouts:
            self._popouts.remove(popout)

    def _open_popout(self) -> None:
        """Snapshot the current chart into a read-only pop-out window."""
        from ui.popout_window import PopoutChartWindow

        if not self._current_symbol:
            self.status_bar.showMessage(
                "Load a symbol before popping out.", 3000
            )
            return
        if len(self._popouts) >= settings.MAX_POPOUTS:
            self.status_bar.showMessage(
                f"Pop-out limit reached ({settings.MAX_POPOUTS}). "
                "Close one to open another.",
                5000,
            )
            return
        # D91 / S-P28-4: an open is ONE transaction — construction, attach,
        # show and the D49.6 tail save. ``popout`` is bound to None *before*
        # the try so a constructor raise reports once through
        # ``_discard_popout(None, exc)`` instead of raising UnboundLocalError
        # from inside the handler that exists to cover it. attach() is already
        # transactional (S-P13-2/D49.2, tightened by P25); the discard closes
        # the constructed window through its own frozen close path, so the
        # record, the one RT hold, the view and the registry entry are all
        # released exactly once.
        popout = None
        try:
            popout = PopoutChartWindow(
                symbol=self._current_symbol,
                timeframe=self._current_tf,
                mode=self.mode_combo.currentText(),
                extended_hours=self.ext_hours_btn.isChecked(),
                host=self,
                parent=self,
                # Q-81/D49.6: the offset is the pop-out view's boot seed —
                # LwcChartView derives the mode from it and publishes the
                # first set_timezone op before any row.
                tz_offset=self._tz_offset,
            )
            popout.attach()
            popout.show()
            # D49.6: persist the threaded offset with the set. attach()'s own
            # save predates the offset (passes none, which preserves); this
            # upsert stamps the main chart's current offset on the same row.
            from data.popout_store import PopoutStore

            PopoutStore.save(
                popout.symbol,
                popout.timeframe,
                popout.mode,
                popout.extended_hours,
                popout._geometry_dict(),
                tz_offset=self._tz_offset,
            )
        except Exception as exc:
            self._discard_popout(popout, exc)
            return
        self.status_bar.showMessage(
            f"Popped out {self._current_symbol} [{self._current_tf}].", 3000
        )

    def _discard_popout(self, popout, exc: Exception) -> None:
        """D91 / S-P28-4: unwind a failed pop-out open — report exactly once.

        ``popout`` may be ``None``: a failure can happen before the window
        exists (a constructor raise), and in that case there is no window to
        touch, only the one report. When a window was constructed, the unwind
        is the window's *own* frozen close path (P25's ``closeEvent`` →
        ``detach``): it deletes the persisted record, releases at most the one
        RT hold it acquired, detaches its view from the still-alive session and
        unregisters in a ``finally``. The explicit unregister afterwards is the
        belt for a close path that itself raised; ``deleteLater()`` drops the
        (already closed) widget. Nothing here reads an attribute of a window it
        did not receive.
        """
        if popout is not None:
            try:
                popout.close()
            except Exception as close_exc:
                _LOG.debug(
                    "Pop-out discard close failed: %s: %s",
                    type(close_exc).__name__,
                    close_exc,
                )
            if popout in self._popouts:
                self._unregister_popout(popout)
            try:
                popout.deleteLater()
            except Exception as delete_exc:
                _LOG.debug(
                    "Pop-out discard deleteLater failed: %s: %s",
                    type(delete_exc).__name__,
                    delete_exc,
                )
        _LOG.warning(
            "Pop-out failed to open (%s): %s", type(exc).__name__, exc
        )
        self.status_bar.showMessage(f"Pop-out failed to open: {exc}", 8000)

    def _ensure_restore_data_path(self, record: dict) -> None:
        """D49.1: cold-restore data-path ensure for one saved pop-out.

        Cache-first (R96): for a symbol with no in-memory session, load the
        cached bars, create the timeframe aggregator, and issue the existing
        history/backfill wave where coverage is incomplete (A121). A symbol
        with a live session already owns all three — nothing is recreated
        (no second aggregator, no second subscription). The realtime hold
        itself rides the pop-out's normal attach() (refcounted: one IBKR
        subscription per symbol).
        """
        symbol = str(record["symbol"]).upper()
        timeframe = record["timeframe"]
        ext_hours = bool(record.get("ext_hours", True))
        if self._sessions.get(symbol) is not None:
            return
        session = self.get_or_create_session(symbol)
        session.prepare_load(timeframe)
        cached = BarCache.get_bars(symbol, timeframe, ext_hours=ext_hours)
        session.set_bars(timeframe, cached)
        now_ts = self._now_ts()
        cached_ts = [b.ts for b in cached]
        missing_spans = find_missing_spans(
            cached_ts,
            now_ts,
            timeframe,
            ext_hours=ext_hours,
            min_sessions=settings.MIN_INTRADAY_SESSIONS,
            is_futures=is_futures_root(symbol),
        )
        plans = plan_requests(missing_spans, timeframe)
        session._backfill_missing_spans = list(missing_spans)
        if plans:
            # ESC-108: an adopted probe contract (per-load, never persisted)
            # survives the restore wave — the freshly resolved symbol has no
            # table row for ``get_contract_for_symbol`` to return. A symbol
            # with neither adoption nor table row queues no wave: a None
            # contract must never reach req_historical_data.
            contract = (
                session._wave_contract or get_contract_for_symbol(symbol)
            )
            if contract is None:
                return
            session.queue_wave_plans(plans, contract, timeframe, ext_hours)

    def _on_viewport_settled(self, oldest_visible_ts: int,
                             following: bool) -> None:
        """P19-T1 (S-P19-1): settled-report fan-out → trigger evaluation.

        Records the fire/silent verdict for the P19-2 issuance seam; issues
        nothing (this phase proves the decision only).
        """
        fire = self.maybe_prefetch(oldest_visible_ts, following)
        self._last_prefetch_decision = {
            "oldest_visible_ts": oldest_visible_ts,
            "following": bool(following),
            "fire": bool(fire),
        }
        # P19-T2 (S-P19-3/S-P19-4): a fired trigger issues exactly one older
        # planner step as an ordinary wave; a mid-wave arrival coalesces via
        # the pending marker instead of cancelling. No session yet issues
        # nothing — the T1 decision-only contract holds wherever no wave can
        # be issued.
        if fire:
            self.maybe_issue_prefetch_wave(
                oldest_visible_ts, following, fire=True
            )

    def maybe_issue_prefetch_wave(self, oldest_visible_ts: int,
                                  following: bool = False,
                                  fire: bool | None = None) -> bool:
        """Single-step ordinary-wave issuance for a fired trigger (S-P19-3).

        Issues exactly one older planner step through the existing
        ``queue_wave_plans`` path — pacing-gated, 120 s watchdog, D53
        indicator state, D56 exactly-once retry, generation-fenced late
        arrivals — for the current (symbol, timeframe, mode) triple. At most
        one wave is ever in flight per triple: a fired trigger arriving
        mid-wave (the DG111 coalesce seam, S-P19-4) never cancels the running
        wave — it sets the session's pending-prefetch marker, consumed on
        completion with a fresh-viewport re-evaluation.

        Returns True when a wave was issued, False otherwise (silent verdict,
        wave already in flight, nothing fetchable, or no session/triple).
        ``fire`` carries an already-computed trigger verdict (the settled
        fan-out above); None re-evaluates from the fresh viewport.
        """
        try:
            visible_ts = int(oldest_visible_ts)
        except (TypeError, ValueError):
            return False
        symbol = self._current_symbol
        timeframe = self._current_tf
        if not symbol or not timeframe:
            return False
        try:
            extended_hours = bool(self.ext_hours_btn.isChecked())
        except (AttributeError, RuntimeError):
            extended_hours = True
        # S-P8-4: daily-and-coarser reads one canonical (ETH) cache, like the
        # load path and the trigger evaluation.
        if is_daily_or_coarser(timeframe):
            extended_hours = True
        session = self._sessions.get(symbol.upper())
        if session is None:
            return False
        # Triple re-validation: a session still on another triple's wave is
        # never repurposed — a load owns triple changes (cancel + generation).
        if (session._wave_timeframe is not None
                and (session._wave_timeframe != timeframe
                     or session._wave_extended_hours != extended_hours)):
            return False
        if fire is None:
            fire = self.maybe_prefetch(visible_ts, following)
        if not fire:
            return False
        # DG111 seam: coalesce, never cancel. The running wave keeps its
        # pacing budget and generation; the marker re-runs the evaluator
        # from the fresh viewport on completion.
        if session._history_req_ids or session._wave_plan_queue:
            session._pending_prefetch = True
            return False
        try:
            cached = BarCache.get_bars(symbol, timeframe,
                                       ext_hours=extended_hours)
        except Exception:
            _LOG.warning("prefetch issuance: cache read failed for %s [%s]",
                         symbol, timeframe)
            return False
        cached_ts = [b.ts for b in cached or []]
        if not cached_ts:
            # Empty cache: the load path owns the first fill, never a prefetch.
            return False
        now_ts = self._now_ts()
        # The trigger consults the planner over the whole cached span (not
        # just the default trailing window) — mirrored here so issuance and
        # the fire decision cannot disagree about what is fetchable.
        span_days = len(trading_days(min(cached_ts), now_ts))
        spans = find_missing_spans(cached_ts, now_ts, timeframe,
                                   trailing_days=span_days,
                                   ext_hours=extended_hours,
                                   is_futures=is_futures_root(symbol))
        plans = plan_requests(spans, timeframe)
        if not plans:
            return False
        # One step: the newest pending chunk — the single
        # TIMEFRAME_CONFIG-duration window adjacent to current coverage — so
        # successive waves extend the frontier monotonically while fetchable.
        session._backfill_missing_spans = list(spans)
        # ESC-108: the adopted probe contract survives the prefetch wave —
        # same ``session._wave_contract`` fallback as the realtime attach
        # (``_attach_live_feed_if_current``). A symbol with neither adoption
        # nor table row issues no wave: a None contract is never queued.
        contract = session._wave_contract or get_contract_for_symbol(symbol)
        if contract is None:
            return False
        session.queue_wave_plans(plans[:1], contract, timeframe,
                                 extended_hours)
        self._raise_backfill_indicator(session)
        # ESC-024: bound the wave exactly like a load wave.
        if session._history_req_ids:
            session._arm_history_wave_watchdog()
        self.status_bar.showMessage(
            f"{symbol} — prefetching 1 historical chunk…", 8000
        )
        return True

    def _consume_pending_prefetch(self, session: TickerSession) -> None:
        """Re-run the evaluator from the fresh viewport (S-P19-4).

        Runs only for the current triple's session: a completed background
        session never issues for a triple the chart has moved past. The
        stored settled reading is re-validated through the normal issuance
        gate (triple + fire + in-flight), so a stale need simply stays silent.
        """
        if session.symbol != self._current_symbol:
            return
        timeframe = self._current_tf
        try:
            extended_hours = bool(self.ext_hours_btn.isChecked())
        except (AttributeError, RuntimeError):
            extended_hours = True
        if is_daily_or_coarser(timeframe):
            extended_hours = True
        if (session._wave_timeframe != timeframe
                or session._wave_extended_hours != extended_hours):
            return
        reading = self._last_prefetch_decision or {}
        self.maybe_issue_prefetch_wave(
            reading.get("oldest_visible_ts"), reading.get("following", False)
        )

    def maybe_prefetch(self, oldest_visible_ts: int,
                       following: bool = False) -> bool:
        """Settled-viewport prefetch trigger evaluation (S-P19-2, D58.1).

        Fire/silent decision only — no wave is issued here (P19-2). Fires
        iff ALL hold: the reading is usable; the current (symbol, timeframe,
        mode) triple has cached bars; the mode-aware distance from the oldest
        visible bar to the oldest cached bar is within T(timeframe) — the
        S-P18-3 initial-frame span (intraday session counts via
        ``session_windows``, daily+ calendar spans), measured back from the
        oldest visible bar with a single-sided boundary (within fires, beyond
        is silent); and the planner reports missing data at or older than
        the visible edge (the next older step is fetchable — a
        weekend-closure-only gap has nothing to fetch, so the planner
        consult stays silent there).

        ``following`` is recorded for the P19-2 issuance seam, not decided
        on: a following-at-edge report over a full buffer is beyond T by
        distance, while a following initial frame within T (daily+) fires as
        an ordinary background wave (AP-P19-4).
        """
        try:
            visible_ts = int(oldest_visible_ts)
        except (TypeError, ValueError):
            return False
        symbol = self._current_symbol
        timeframe = self._current_tf
        if not symbol or not timeframe:
            return False
        # S-P19-2 trigger table: the S-P18-3 spans reused as lookahead.
        from ui.lwc_view import (FRESH_FRAME_DAILY_SPAN_DAYS,
                                 FRESH_FRAME_INTRADAY_SESSIONS)
        if timeframe in FRESH_FRAME_INTRADAY_SESSIONS:
            sessions = FRESH_FRAME_INTRADAY_SESSIONS[timeframe]
        elif timeframe in FRESH_FRAME_DAILY_SPAN_DAYS:
            sessions = None
        else:
            return False
        try:
            extended_hours = bool(self.ext_hours_btn.isChecked())
        except (AttributeError, RuntimeError):
            extended_hours = True
        # S-P8-4: daily+ reads one canonical (ETH) cache, like the load path.
        if is_daily_or_coarser(timeframe):
            extended_hours = True
        try:
            cached = BarCache.get_bars(symbol, timeframe,
                                       ext_hours=extended_hours)
        except Exception:
            _LOG.warning("maybe_prefetch: cache read failed for %s [%s]",
                         symbol, timeframe)
            return False
        # P33/D119 (S-P33-5): a cache already at the retention floor has no
        # headroom — a prefetch could only fetch what the finalise immediately
        # prunes, so nothing is planned and the next settle re-arms nothing.
        # The gate sits ahead of the planner consult below by design.
        if len(cached or []) >= floor_bar_budget(timeframe, extended_hours):
            return False
        cached_ts: list[int] = []
        for bar in cached or []:
            try:
                cached_ts.append(int(bar.ts))
            except (AttributeError, TypeError, ValueError):
                continue
        if not cached_ts:
            # Empty cache: the load path owns the first fill, never a prefetch.
            return False
        oldest_cached = min(cached_ts)
        if sessions is not None:
            # Intraday: the Nth session start back from the oldest visible
            # bar (mode-aware via session_windows, mirroring
            # fresh_frame_cutoff without its oldest-loaded clamp — the clamp
            # would pin the cutoff to the cache edge and always fire). The
            # range end includes the visible bar's own session: a settled
            # report opening exactly at a session open would otherwise drop
            # its own window from the clip and shift the single-sided
            # boundary by one session. The padding holds the Nth session
            # back across weekends, holidays and half-days even for the
            # widest table entry (doubled sessions plus margin).
            lookback = (sessions * 2 + 40) * 86400
            windows = session_windows(visible_ts - lookback, visible_ts + 1,
                                      extended_hours)
            starts = sorted(win["start_ts"] for win in windows)
            if not starts:
                return False
            cutoff = (starts[-sessions] if len(starts) >= sessions
                      else starts[0])
        else:
            cutoff = (visible_ts
                      - FRESH_FRAME_DAILY_SPAN_DAYS[timeframe] * 86400)
        if oldest_cached < cutoff:
            return False
        now_ts = self._now_ts()
        # The trigger consults the planner over the whole cached span (not
        # just the default trailing window): day presence already spans the
        # cache, and the bar-level pass must too, so a cached hole at or
        # older than the visible edge — the next older step this trigger
        # exists to fetch — is fetchable wherever it sits in the cache.
        span_days = len(trading_days(oldest_cached, now_ts))
        spans = find_missing_spans(cached_ts, now_ts, timeframe,
                                   trailing_days=span_days,
                                   ext_hours=extended_hours,
                                   is_futures=is_futures_root(symbol))
        return any(span.start_ts <= visible_ts for span in spans)

    def _restore_popouts(self) -> None:
        """D24.9: re-open persisted pop-outs after connect.

        Lazy attach, cache-first render: the session syncs from cache on
        attach; the RT subscription follows the normal pacing path.
        D49.1: session-less symbols are ensured through the cached-bars →
        aggregator → realtime/backfill data path before the window opens.

        Runs on every (re)connect: records whose symbol/timeframe/mode is
        already open are skipped so a reconnect never duplicates windows
        or breaches the pop-out cap. Disconnected restore stays a D14-style
        no-op (status message, no request).
        """
        from ui.popout_window import PopoutChartWindow

        if not self._ibkr_connected:
            self.status_bar.showMessage(
                "Pop-out restore skipped — disconnected from IBKR.", 5000
            )
            return
        try:
            from data.popout_store import PopoutStore

            saved = PopoutStore.load_all()
        except Exception as exc:
            _LOG.warning("Pop-out restore failed: %s", exc)
            return
        open_keys = {
            (p.symbol.upper(), p.timeframe, p.mode) for p in self._popouts
        }
        for record in saved:
            if len(self._popouts) >= settings.MAX_POPOUTS:
                break
            key = (
                str(record["symbol"]).upper(),
                record["timeframe"],
                record["mode"],
            )
            if key in open_keys:
                continue
            popout = None
            try:
                self._ensure_restore_data_path(record)
                # D49.6 (A134): apply the stored offset; a pre-change save
                # without the field (NULL/missing) falls back to the main
                # chart's current offset — never a silent UTC default.
                # Q-81: the view derives its boot mode from this offset
                # (0 -> UTC, non-zero -> Eastern Time) and seeds it as the
                # first interaction op, so the restored pop-out paints in the
                # stored zone on its first frame.
                stored = record.get("tz_offset", None)
                offset = stored if stored is not None else self._tz_offset
                popout = PopoutChartWindow(
                    symbol=record["symbol"],
                    timeframe=record["timeframe"],
                    mode=record["mode"],
                    extended_hours=record["ext_hours"],
                    host=self,
                    parent=self,
                    tz_offset=offset,
                )
                popout.attach()
                popout.apply_geometry(record["geometry"])
                popout.show()
                open_keys.add(key)
            except Exception as exc:
                # D91 / S-P28-4: the same one-transaction rule as
                # ``_open_popout`` — a data-path failure, a constructor raise
                # or an attach/save failure reports once, leaves no window
                # behind (``popout`` may still be None), and the loop keeps
                # going to the next record.
                self._discard_popout(popout, exc)
                _LOG.warning(
                    "Pop-out restore failed for %s: %s",
                    record.get("symbol"),
                    exc,
                )

    @property
    def primary_session(self) -> TickerSession | None:
        return self._primary_session

    def _set_primary_session(self, session: TickerSession | None) -> None:
        """Point the main chart at a session, rewiring the view signals."""
        if self._primary_session is session:
            return
        # Note: alarm_triggered is connected once per session at creation
        # (get_or_create_session) — it is window-global, not primary-only.
        old = self._primary_session
        if old is not None:
            for sig, slot in (
                (old.bar_updated, self._on_primary_bar_updated),
                (old.bars_refreshed, self._on_primary_bars_refreshed),
                (old.stream_health_changed,
                 self._on_primary_stream_health_changed),
            ):
                try:
                    sig.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
        self._primary_session = session
        if session is not None:
            session.bar_updated.connect(self._on_primary_bar_updated)
            session.bars_refreshed.connect(self._on_primary_bars_refreshed)
            session.stream_health_changed.connect(
                self._on_primary_stream_health_changed
            )

    def _on_primary_bar_updated(self, bar: Bar, is_new_candle: bool) -> None:
        if bar.timeframe != self._current_tf:
            return
        self.chart_panel.update_last_bar(bar, is_new_candle)

    def _on_primary_bars_refreshed(self, timeframe: str, bars: list) -> None:
        if timeframe != self._current_tf:
            return
        self.chart_panel.update_chart(bars)

    def _on_primary_stream_health_changed(self) -> None:
        self._update_stream_badge()

    # Facade properties: the chart data-plane attributes that tests and
    # legacy call sites read. They delegate to the primary session (the
    # session backing the main chart's current symbol), falling back to the
    # _current_symbol session when the primary isn't wired yet (tests set
    # _current_symbol directly).
    def _session_for_facade(self) -> TickerSession | None:
        s = self._primary_session
        if s is None and self._current_symbol:
            s = self._sessions.get(self._current_symbol.upper())
        return s

    @property
    def _aggregator(self) -> BarAggregator | None:
        s = self._session_for_facade()
        return s.aggregator_for(self._current_tf) if s else None

    @property
    def _rt_req_id(self) -> int | None:
        s = self._session_for_facade()
        return s.rt_req_id if s else None

    @_rt_req_id.setter
    def _rt_req_id(self, value: int | None) -> None:
        # Legacy direct assignment (tests, teardown paths). Routes into the
        # primary session without touching the routing table — subscribe-time
        # registration is the table's only writer.
        if self._primary_session is not None:
            self._primary_session._rt_req_id = value

    @property
    def _last_chart_price(self) -> float | None:
        s = self._session_for_facade()
        return s.last_chart_price if s else None

    @_last_chart_price.setter
    def _last_chart_price(self, value: float | None) -> None:
        self.get_or_create_session(self._current_symbol).last_chart_price = value

    @property
    def _current_alarms(self) -> list:
        s = self._session_for_facade()
        return s.alarms if s is not None else []

    @_current_alarms.setter
    def _current_alarms(self, value: list) -> None:
        self.get_or_create_session(self._current_symbol).set_alarms(value)

    @property
    def _stream_health(self) -> StreamHealth | None:
        s = self._session_for_facade()
        return s.stream_health if s is not None else None

    @property
    def _rt_seen(self) -> bool:
        # D27.1 guard: True once a realtime bar was observed since load.
        s = self._session_for_facade()
        return s._rt_seen if s is not None else False

    @_rt_seen.setter
    def _rt_seen(self, value: bool) -> None:
        if self._primary_session is not None:
            self._primary_session._rt_seen = value

    # D28.2 history-wave facades (tests read these; the state lives on the
    # session). Setters route into the current symbol's session.
    @property
    def _history_req_ids(self) -> set[int]:
        s = self._session_for_facade()
        return s._history_req_ids if s is not None else set()

    @property
    def _pending_bars(self) -> list:
        s = self._session_for_facade()
        return s._pending_bars if s is not None else []

    @_pending_bars.setter
    def _pending_bars(self, value: list) -> None:
        s = self._session_for_facade()
        if s is not None:
            s._pending_bars = value

    @property
    def _history_wave_timer(self):
        s = self._session_for_facade()
        return s._history_wave_timer if s is not None else None

    @property
    def _history_generation(self) -> int:
        s = self._session_for_facade()
        return s._history_generation if s is not None else 0

    @_history_generation.setter
    def _history_generation(self, value: int) -> None:
        s = self._session_for_facade()
        if s is not None:
            s._history_generation = value

    @property
    def _backfill_failed_req_ids(self) -> set[int]:
        s = self._session_for_facade()
        return s._backfill_failed_req_ids if s is not None else set()

    def _history_event_accepted(self, req_id: int) -> bool:
        """Test seam: True only for a reqId in the current wave generation."""
        s = self._session_for_facade()
        return s._history_event_accepted(req_id) if s is not None else False

    @property
    def _current_studies(self) -> list[dict]:
        s = self._session_for_facade()
        return s.studies if s is not None else []

    @_current_studies.setter
    def _current_studies(self, value: list[dict]) -> None:
        s = self._session_for_facade()
        if s is not None:
            s.set_studies(value)

    @property
    def _prime_req_id(self) -> int | None:
        s = self._session_for_facade()
        return s._prime_req_id if s is not None else None

    @_prime_req_id.setter
    def _prime_req_id(self, value: int | None) -> None:
        s = self._session_for_facade()
        if s is not None:
            s._prime_req_id = value

    # ── Connection slots ──────────────────────────────────────────────────────

    def _update_conn_badge(self):
        """S-P23-24: the badge states the connection, not the account.

        D40: while TWS is gone the badge shows the paused monitoring
        state (owner-approved wording), never a green "connected".
        """
        text, color = conn_badge_text(monitoring_paused=self._tws_paused)
        self.conn_badge.setText(text)
        self.conn_badge.setStyleSheet(f"color: {color};")

    def _on_connected(self):
        # S-P28-11/AC-D89.2: a pre-drop retry deadline must never act on a
        # post-drop subscription. The replay below resets health itself, and
        # that reset is what re-arms anything — no timer carries over.
        self._rt_retry_timer.stop()
        self._ibkr_connected = True
        self._tws_paused = False
        self.watchlist_panel.set_add_enabled(True)
        # D39.1: search box enabled on connect.
        self.watchlist_panel.set_search_enabled(True)
        self._symbol_search.set_connected(True)
        self._update_conn_badge()
        self.load_btn.setEnabled(True)
        self.status_bar.showMessage(f"Connected — IBKR port {settings.IBKR_PORT}")
        self._restore_watchlist()
        # D65/AC-D65.14 (iii): resume the frozen option walk from the SAME
        # anchor before the replay re-issues its lines; the replay's rebind
        # hooks then repoint every leg's reqId (no re-seed).
        if self._option_active:
            self._option_engine.on_reconnected()
        self._replay_subscriptions()
        # S-P28-1: a refused attach is owed once on the next connect; the
        # replay above cannot pay it (a refused attach registered nothing).
        self._attach_deferred_rt_feeds()
        # D24.9: restore pop-outs after connect (lazy attach, cache-first).
        self._restore_popouts()
        # AC-D98.1: all outages resume the same way — reconcile first so
        # sessions created for active alarms exist, then re-seed every
        # session (first tick seeds, no evaluation) and collect the
        # intervals. A first connect follows no outage, so resume_all()
        # leaves D25.2's 1m-cache seed alone.
        self.alarm_monitor.reconcile()
        _gaps = self.alarm_monitor.resume_all()
        if _gaps:
            self.status_bar.showMessage(
                self.alarm_monitor.format_gap_report(_gaps), 30000
            )

    def _restore_watchlist(self):
        """Repopulate the panel from the DB, idempotently (AC-D22.7.2).

        Runs on every connect — the initial one and each reconnect. It clears the
        panel first so a repeat run reproduces exactly the persisted set with no
        duplicate rows.

        ``DEFAULT_WATCHLIST`` is seeded only on a genuine first run: the DB list
        is empty *and* the ``watchlist/configured`` sentinel is unset (A52/DG44).
        An explicitly emptied list (sentinel set) stays empty. A non-empty list
        is authoritative and sets the sentinel so it is never re-seeded later.
        """
        self.watchlist_panel.clear()
        saved = db.get_watchlist()
        symbols = [sym for sym, _cat in saved] if saved else []
        if symbols:
            self._settings.setValue(WATCHLIST_CONFIGURED_KEY, True)
        elif not self._settings.value(
            WATCHLIST_CONFIGURED_KEY, False, type=bool
        ):
            symbols = list(DEFAULT_WATCHLIST)
            db.set_watchlist(symbols)
            self._settings.setValue(WATCHLIST_CONFIGURED_KEY, True)
        for sym in symbols:
            self.watchlist_panel.add_symbol(
                sym, get_contract_for_symbol(sym) or get_probe_contract(sym)
            )

    def _on_contract_lookup_finished(
        self, request_id: int, symbol: str, ok: bool, reason: str
    ) -> None:
        """Validation-result slot for a bounded contract-details lookup.

        D22 Phase 4 constructs and wires the ``ContractLookupService`` and routes
        its ``lookup_finished`` signal here. The signal is routed to the add-flow
        decision (:meth:`_on_watchlist_symbol_validated`), which applies the
        exactly-once result: add on ``ok`` while still connected, error otherwise.

        D39.1: search-result selections share the bounded lookup; they are
        keyed in ``_pending_search_select`` and branch to chart loading.
        """
        # D65: the SPX underlying index lookup feeds the chain request; its
        # conId is the only thing the sec-def call needs from contract details.
        if (self._option_chain_lookup_id is not None
                and request_id == self._option_chain_lookup_id):
            self._option_chain_lookup_id = None
            details = self._contract_lookup.take_details(request_id)
            if not ok or details is None:
                self._option_chain_failed(reason)
                return
            underlying = getattr(details, "contract", None)
            con_id = int(getattr(underlying, "conId", 0) or 0)
            self._option_issue_chain(con_id)
            return
        if request_id in self._pending_probes:
            self._on_probe_lookup_finished(request_id, symbol, ok, reason)
            return
        if request_id in self._pending_search_select:
            self._on_search_sample_validated(request_id, ok, reason)
            return
        self._on_watchlist_symbol_validated(request_id, symbol, ok, reason)

    # ── Symbol search (D39.1) ────────────────────────────────────────────

    def _on_search_finished(
        self, req_id: int, pattern: str, ok: bool, samples_or_reason
    ) -> None:
        """Show search results, or a clear failure state (never silent)."""
        if ok:
            # The box may have been cleared while the request was in flight —
            # never pop results over an empty query.
            if not self.watchlist_panel.search_box.text().strip():
                self.watchlist_panel.clear_search_results()
                return
            self.watchlist_panel.show_search_results(samples_or_reason or [])
        else:
            self.watchlist_panel.clear_search_results()
            reason = samples_or_reason or "search failed"
            self.status_bar.showMessage(f"Symbol search: {reason}.", 4000)

    def _on_search_sample_selected(self, desc) -> None:
        """A search result was picked → resolve its contract, then chart it.

        Contract resolution reuses the bounded D22 ``ContractLookupService``
        (exactly-once, 5s cap, cancelled on disconnect).
        """
        contract = getattr(desc, "contract", None)
        if contract is None:
            self.status_bar.showMessage(
                "Symbol search: no contract on the selected result.", 4000)
            return
        symbol = (getattr(contract, "symbol", "") or "").upper()
        if not symbol:
            self.status_bar.showMessage(
                "Symbol search: empty symbol on the selected result.", 4000)
            return
        if not self._ibkr_connected:
            self.status_bar.showMessage(
                "Not connected to IBKR — cannot resolve the selection.", 4000)
            return
        req_id = self._contract_lookup.request(symbol, contract)
        self._pending_search_select[req_id] = desc
        self.status_bar.showMessage(f"Resolving {symbol}…", 3000)

    def _on_search_sample_validated(
        self, request_id: int, ok: bool, reason: str
    ) -> None:
        """Apply a resolved search selection: load its chart (AC-D39.1)."""
        desc = self._pending_search_select.pop(request_id, None)
        if desc is None:
            return  # late / unknown — never mutate state
        contract = getattr(desc, "contract", None)
        symbol = (getattr(contract, "symbol", "") or "").upper()
        if not ok or not symbol:
            self.status_bar.showMessage(
                f"Could not resolve {symbol or 'selection'}: "
                f"{reason or 'contract not found'}",
                5000,
            )
            return
        if not self._ibkr_connected:
            self.status_bar.showMessage(
                f"Could not load {symbol}: disconnected.", 5000)
            return
        self.load_chart(symbol)
        self.status_bar.showMessage(f"Loaded {symbol}.", 3000)

    # ── Add / remove flow (D22 Phase 4) ───────────────────────────────────────

    def _on_watchlist_symbol_add_requested(self, symbol: str) -> None:
        """Handle an "add symbol" intent (AC-D22.8.1 .. AC-D22.8.3).

        Order of refusal: blank input, then a disconnected window
        (AC-D22.5 gate), then a case-insensitive duplicate of the persisted
        watchlist (AC-D22.3). Only a non-empty, non-duplicate symbol while
        connected proceeds to a bounded ``ContractLookupService`` request; the
        row/subscription/persistence happens only once that lookup resolves
        ``ok=True`` (see :meth:`_on_watchlist_symbol_validated`).
        """
        sym = normalise_symbol(symbol)
        if not sym:
            self.status_bar.showMessage("Enter a symbol to add.", 3000)
            return
        if not self._ibkr_connected:
            self.status_bar.showMessage(
                "Not connected to IBKR — cannot add symbols.", 3000
            )
            return
        saved = db.get_watchlist()
        if symbol_in_list(sym, [s for s, _cat in saved]):
            self.status_bar.showMessage(
                f"{sym} is already in the watchlist.", 3000
            )
            return
        req_id = self._contract_lookup.request(
            sym, get_contract_for_symbol(sym) or get_probe_contract(sym)
        )
        self._pending_watchlist_add[req_id] = sym
        self.status_bar.showMessage(f"Validating {sym}…", 3000)

    def _on_watchlist_symbol_validated(
        self, request_id: int, symbol: str, ok: bool, reason: str
    ) -> None:
        """Apply a resolved contract lookup (AC-D22.8.3 / AC-D22.8.4).

        The pending entry is dropped first, so a duplicate/late result for the
        same reqId is a no-op. ``ok=False`` (no contract / IBKR error / timeout)
        or a disconnected window (a drop mid-flight) surfaces an error and adds,
        subscribes and persists **nothing**. ``ok=True`` while connected adds the
        row (which issues ``req_mkt_data``), persists it and sets the configured
        sentinel so the emptied/added list is never re-seeded.
        """
        sym = self._pending_watchlist_add.pop(request_id, None)
        if sym is None:
            return  # late / unknown / already-rejected lookup — never mutate state
        if not ok:
            self.status_bar.showMessage(
                f"Could not add {sym}: {reason or 'contract not found'}", 5000
            )
            return
        if not self._ibkr_connected:
            self.status_bar.showMessage(
                f"Could not add {sym}: disconnected.", 5000
            )
            return
        # S-P20-3a: an unknown symbol validated ok carries the TWS-resolved
        # contract in the lookup's retained first details (no table row).
        _validated_details = self._contract_lookup.take_details(request_id)
        _validated_contract = (
            getattr(_validated_details, "contract", None)
            if _validated_details is not None else None
        )
        self.watchlist_panel.add_symbol(
            sym,
            get_contract_for_symbol(sym)
            or _validated_contract
            or get_probe_contract(sym),
        )
        db.add_watchlist_symbol(sym)
        self._settings.setValue(WATCHLIST_CONFIGURED_KEY, True)
        self.status_bar.showMessage(f"Added {sym}.", 3000)

    def _on_watchlist_symbol_remove_requested(self, symbol: str) -> None:
        """Handle a "remove symbol" intent (AC-D22.8.5).

        Removal is allowed regardless of connection state: the panel drops the
        row and cancels that row's market-data subscription, the DB removal is
        persisted (renumbering survivors), and the configured sentinel is set so
        an emptied list stays empty on the next restore.
        """
        sym = normalise_symbol(symbol)
        if not sym:
            return
        self.watchlist_panel.remove_symbol(sym)
        db.remove_watchlist_symbol(sym)
        self._settings.setValue(WATCHLIST_CONFIGURED_KEY, True)
        self.status_bar.showMessage(f"Removed {sym}.", 3000)

    def _reject_pending_watchlist_adds(self) -> bool:
        """Reject every in-flight add after a transport drop (AC-D22.8.4).

        ``ContractLookupService.cancel_all`` drops its pending requests without
        emitting, so the window's own pending map is what lets the drop be
        surfaced. Clearing it means a late ``lookup_finished`` for a pre-drop
        reqId can neither add nor persist anything. Returns True when at least
        one add was rejected.
        """
        if not self._pending_watchlist_add:
            return False
        symbols = sorted(set(self._pending_watchlist_add.values()))
        self._pending_watchlist_add.clear()
        self.status_bar.showMessage(
            "Connection lost — add cancelled for "
            f"{', '.join(symbols)}. Nothing was added.",
            5000,
        )
        return True

    def _replay_subscriptions(self):
        """Re-issue live subscriptions after reconnection (D27.3).

        Chart RT bars and S0 generic-tick subscriptions replay through the
        subscription registry, which rebinds the new reqIds into the routing
        state. D65 option legs replay through the same registry under the
        ``OPTION_LEGS`` tag, each with a ``reissue`` (a fresh ``reqMktData``)
        and a ``rebind`` that repoints the engine's leg → reqId map.
        Watchlist market-data is re-issued by ``_restore_watchlist``'s
        clear+re-add path (pinned by AC-D22.7.2), so MARKET_DATA stays
        excluded here — replaying it too would double-subscribe every row.

        P26/D71: the pass is one transaction over the union of the pacing
        budgets it spends (realtime slots and the generic minimum-interval
        gate), and it retires every line it supersedes through the resolvers
        installed beside ``self.sub_manager`` in ``__init__``. A refusal is
        one deferral for the whole registry — never a partial pass, never
        stacked retries.

        D28.1: all-or-nothing under pacing pressure — defer the whole replay
        via singleShot, never sleep. The callback is epoch-guarded: a newer
        replay (another reconnect, or a drop that makes this wait stale)
        bumps ``_replay_serial``, so an older scheduled callback returns
        without re-issuing anything.
        """
        serial = int(getattr(self, "_replay_serial", 0)) + 1
        self._replay_serial = serial
        try:
            self.sub_manager.replay_all(
                include_types={RT_BARS, S0_TICKS, OPTION_LEGS})
        except PacingExceeded as e:
            self.status_bar.showMessage(
                f"Subscription replay pacing-limited, "
                f"retrying in {e.wait_seconds:.0f}s…",
                15000,
            )

            def _resume_replay(serial=serial):
                if int(getattr(self, "_replay_serial", 0)) != serial:
                    return
                self._replay_subscriptions()

            QTimer.singleShot(
                int(e.wait_seconds * 1000), _resume_replay
            )

    # ── D65 option spreads: the live wiring (P23-05) ──────────────────────
    #
    # The engine is pure: it emits an ``Actions`` plan and the window applies
    # it. Every leg (and the single spot line) lives in ``self.sub_manager``
    # under the panel's tag with a ``reissue`` hook (a fresh ``reqMktData``)
    # and a ``rebind`` hook that repoints the engine's leg → reqId map, so the
    # D27.3 replay re-issues option lines without duplicating a subscription.
    # Nothing here ever reaches an order call: option data is display-only.

    def _on_option_toggle_clicked(self, on: bool) -> None:
        """The panel's Red/OFF↔Green/ON toggle drives the engine lifecycle."""
        if on:
            self._option_start()
        else:
            self._option_stop()

    def _option_start(self) -> None:
        """Switch ON: chain discovery, the spot tier, the 1 s cadence."""
        if self._option_active:
            return
        self._option_active = True
        self._option_cutoff = False
        self._option_engine.toggle_on()
        self.option_spreads_panel.set_status("")
        self._option_empty_text = None
        self._option_status = None
        self._option_seed_was_active = False
        self._option_chain_error = False
        if self._option_cutoff_reached():
            self._option_enter_cutoff()
            return
        # Tier 3a pushes the chart's own price; tier 3b opens the one line.
        self._option_sync_spot_source()
        self._option_ensure_spot()
        self._option_request_chain()
        self._option_eval_timer.start()

    def _option_stop(self) -> None:
        """Switch OFF: release every line and discard the session engine."""
        self._option_active = False
        self._option_cutoff = False
        self._option_eval_timer.stop()
        for leg in list(self._option_leg_req):
            self._option_cancel_leg(leg)
        self._option_cancel_spot()
        if self._option_chain_lookup_id is not None:
            self._contract_lookup.cancel(self._option_chain_lookup_id)
            self._option_chain_lookup_id = None
        self._option_chain_req_id = None
        self._option_chain_params = []
        self._option_leg_quotes.clear()
        # A retry queued by a PacingExceeded before OFF must not open a line
        # after it; _option_subscribe_leg/_option_ensure_spot re-check the
        # panel state on every deferred call.
        self._option_engine.take_messages()
        # The engine owns the reset (AC-D65.9): the same instance drops its
        # whole session while its clock seam and Target survive, so OFF never
        # re-enters SpreadEngine.__init__.
        self._option_engine.toggle_off()
        self._option_status = None
        self._option_empty_text = None
        self._option_seed_was_active = False
        self._option_chain_error = False
        self.option_spreads_panel.set_status("")
        self.option_spreads_panel.apply_snapshot([], [])
        self.option_spreads_panel.set_empty_state(OPTION_EMPTY_TEXT)

    # ── The 16:15 ET cutoff (AC-D65.8) ───────────────────────────────────

    def _option_et_now(self) -> datetime:
        """The ET clock the cutoff reads (a seam the tests can pin)."""
        return datetime.now(_EASTERN)

    def _option_cutoff_reached(self) -> bool:
        now = self._option_et_now()
        return (int(now.hour), int(now.minute)) >= OPTION_CUTOFF_ET

    def _option_enter_cutoff(self) -> None:
        """The post-16:15-ET state: no chain, no lines, empty ladders."""
        if self._option_cutoff:
            return
        self._option_cutoff = True
        self._option_eval_timer.stop()
        for leg in list(self._option_leg_req):
            self._option_cancel_leg(leg)
        self._option_cancel_spot()
        if self._option_chain_lookup_id is not None:
            self._contract_lookup.cancel(self._option_chain_lookup_id)
            self._option_chain_lookup_id = None
        self._option_chain_req_id = None
        self._option_chain_params = []
        self._option_leg_quotes.clear()
        self._option_engine.take_messages()
        # AC-D65.8: the cutoff ends the session just like OFF -- the engine's
        # legs, anchors and quotes are discarded so no stale price survives and
        # no deferred retry can re-open a line after 16:15 ET. The engine's own
        # reset keeps the clock seam and the Target and never re-runs __init__.
        self._option_engine.reset_session()
        self._option_seed_was_active = False
        self._option_chain_error = False
        self._option_empty_text = OPTION_CUTOFF_EMPTY_STATE
        self.option_spreads_panel.apply_snapshot([], [])
        self.option_spreads_panel.set_empty_state(OPTION_CUTOFF_EMPTY_STATE)
        self.option_spreads_panel.set_status(OPTION_CUTOFF_MESSAGE)

    # ── Chain discovery (SPX IND conId → reqSecDefOptParams) ─────────────

    def _option_request_chain(self) -> None:
        """Resolve the SPX index conId, then ask for its option chain."""
        if not self._option_active or self._option_cutoff:
            return
        self._option_chain_params = []
        self._option_chain_req_id = None
        try:
            underlying = get_index_contract(SPX_OPTION_SYMBOL)
        except ValueError:
            self._option_chain_failed("unknown index")
            return
        try:
            lookup_id = int(
                self._contract_lookup.request(SPX_OPTION_SYMBOL, underlying)
            )
        except PacingExceeded as exc:
            QTimer.singleShot(
                max(int(exc.wait_seconds * 1000), 250), self._option_request_chain
            )
            return
        except IBKRNotReady:
            self._option_chain_failed("not connected")
            return
        self._option_chain_lookup_id = lookup_id
        # Chain-discovery errors never reach the generic status line.
        self._option_quiet_ids.add(lookup_id)

    def _option_chain_failed(self, reason: str = "") -> None:
        """One panel message naming the actual cause; the ladders stay empty.

        Q-74: a discovery failure is not an empty expiry. Each cause gets its
        own empty-state text and status line (never the no-0DTE claim, and
        never "refused" for a missing connection), and the reason is logged
        once. The 16:15 ET cutoff owns the panel state, so a late failure must
        not overwrite the cutoff message with a failure.
        """
        self._option_chain_lookup_id = None
        self._option_chain_req_id = None
        if self._option_cutoff:
            return
        cause = str(reason or "").strip()
        folded = cause.lower()
        if "not connected" in folded:
            empty_text = OPTION_CHAIN_NOT_CONNECTED_EMPTY_STATE
            message = OPTION_CHAIN_NOT_CONNECTED_MESSAGE
        elif "unknown index" in folded:
            empty_text = OPTION_CHAIN_UNKNOWN_INDEX_EMPTY_STATE
            message = OPTION_CHAIN_UNKNOWN_INDEX_MESSAGE
        else:
            empty_text = OPTION_CHAIN_LOOKUP_FAILED_EMPTY_STATE
            message = OPTION_CHAIN_LOOKUP_FAILED_MESSAGE
        self._option_chain_error = True
        self._option_empty_text = empty_text
        _LOG.warning(
            "0DTE SPXW chain discovery failed (%s).",
            cause or "no cause given",
        )
        self.option_spreads_panel.set_empty_state(empty_text)
        self.option_spreads_panel.set_status(message)

    def _option_issue_chain(self, con_id: int) -> None:
        """Issue the one ``reqSecDefOptParams`` for the resolved underlying."""
        if not self._option_active or self._option_cutoff:
            return
        try:
            req_id = int(
                self.md_manager.req_sec_def_opt_params(
                    SPX_OPTION_SYMBOL, "", "IND", int(con_id)
                )
            )
        except PacingExceeded as exc:
            QTimer.singleShot(
                max(int(exc.wait_seconds * 1000), 250),
                lambda: self._option_issue_chain(con_id),
            )
            return
        except (IBKRNotReady, ValueError):
            self._option_chain_failed("not connected")
            return
        self._option_chain_req_id = req_id
        self._option_quiet_ids.add(req_id)

    def _on_option_params(self, req_id: int, params) -> None:
        if self._option_chain_req_id != req_id:
            return  # late / foreign chain response
        self._option_chain_params.append(params)

    def _on_option_params_end(self, req_id: int) -> None:
        if self._option_chain_req_id != req_id:
            return
        self._option_chain_req_id = None
        collected = self._option_chain_params
        self._option_chain_params = []
        series = select_zero_dte_series(
            collected, today_expiry_yyyymmdd()
        )
        if series is None:
            # AC-D65.8: the chain-level empty state, one latched message.
            self._option_engine.on_no_expiry()
            self._option_empty_text = OPTION_NO_0DTE_TEXT
        else:
            self._option_engine.on_chain(series)
            self._option_expiry = str(series.expiry)
            self._option_empty_text = None
        self._option_eval_step()

    # ── The spot line and its three tiers (AC-D65.15) ────────────────────

    def _option_chart_spot(self) -> float | None:
        """Tier 3a's source: the chart's own price, ONLY on SPX itself.

        On any other charted symbol that value is another instrument's price
        and is *not* a spot source — an SPX ``TickerSession`` in the background
        does not change that.
        """
        symbol = str(getattr(self, "_current_symbol", "") or "").strip().upper()
        if symbol != SPX_OPTION_SYMBOL:
            return None
        try:
            value = float(self._last_chart_price)
        except (TypeError, ValueError):
            return None
        return value if value > 0 else None

    def _option_spot_needed(self) -> bool:
        """True when tier 3b applies (no usable chart price)."""
        return self._option_chart_spot() is None

    def _option_sync_spot_source(self) -> None:
        """Keep the engine's spot on tier 3a and never alongside a chart price."""
        chart = self._option_chart_spot()
        if chart is None:
            return
        self._option_engine.on_spot(chart)
        if self._option_spot_req_id is not None:
            self._option_cancel_spot()

    def _option_ensure_spot(self) -> None:
        """Open the ONE dedicated SPX line when tier 3b applies (never two)."""
        if not self._option_active or self._option_cutoff:
            return
        if self._option_chart_spot() is not None:
            return  # tier 3a: the chart's own last price IS the spot
        if self._option_spot_req_id is not None:
            return
        if not self._guard_md_lines(SPX_OPTION_SYMBOL, "option spot"):
            return
        try:
            req_id = int(
                self.md_manager.req_mkt_data(
                    get_index_contract(SPX_OPTION_SYMBOL)
                )
            )
        except PacingExceeded as exc:
            QTimer.singleShot(
                max(int(exc.wait_seconds * 1000), 250), self._option_ensure_spot
            )
            return
        except (IBKRNotReady, ValueError):
            return
        self._option_spot_req_id = req_id
        self.sub_manager.subscribe(
            SPX_OPTION_SYMBOL,
            req_id,
            OPTION_LEGS,
            reissue=self._option_reissue_spot,
            rebind=self._option_rebind_spot,
        )

    def _option_reissue_spot(self) -> int:
        req_id = int(
            self.md_manager.req_mkt_data(get_index_contract(SPX_OPTION_SYMBOL))
        )
        self._option_spot_req_id = req_id
        return req_id

    def _option_rebind_spot(self, new_req_id: int) -> None:
        self._option_spot_req_id = int(new_req_id)

    def _option_cancel_spot(self) -> None:
        req_id = self._option_spot_req_id
        if req_id is None:
            return
        self._option_spot_req_id = None
        self.sub_manager.unsubscribe(req_id)
        self.md_manager.cancel_mkt_data(req_id)

    # ── Per-leg lines ────────────────────────────────────────────────────

    def _option_subscribe_leg(self, leg: LegKey) -> None:
        if not self._option_active or self._option_cutoff:
            # A QTimer.singleShot retry queued by a PacingExceeded can fire
            # after the panel went OFF or crossed the cutoff; it must never
            # open a line while the panel is off (AC-D65.9).
            return
        if leg in self._option_leg_req:
            return
        if leg not in self._option_engine.live_legs():
            return  # a deferred retry whose window has since moved on
        if not self._guard_md_lines(SPX_OPTION_SYMBOL, "option leg"):
            return
        try:
            contract = get_option_contract(
                SPX_OPTION_SYMBOL, self._option_expiry, leg.strike, leg.right
            )
            req_id = int(self.md_manager.req_mkt_data(contract))
        except PacingExceeded as exc:
            # Q-41 / D28.1: never drop a leg on pacing — defer and retry (the
            # engine still holds the leg's line, so this cannot double-subscribe).
            QTimer.singleShot(
                max(int(exc.wait_seconds * 1000), 250),
                lambda leg=leg: self._option_subscribe_leg(leg),
            )
            return
        except (IBKRNotReady, ValueError):
            return
        self._option_leg_req[leg] = req_id
        self._option_req_ids[req_id] = leg
        self.sub_manager.subscribe(
            f"{SPX_OPTION_SYMBOL} {leg.right} {float(leg.strike):g}",
            req_id,
            OPTION_LEGS,
            reissue=lambda leg=leg: self._option_reissue_leg(leg),
            rebind=lambda new_id, leg=leg: self._option_rebind_leg(leg, new_id),
        )

    def _option_reissue_leg(self, leg: LegKey) -> int:
        """The replay hook: one fresh ``reqMktData`` for the same contract.

        P26/D71: the old reqId is no longer dropped here "silently"; the
        replay's retire phase cancels it through
        ``_retire_option_subscription`` once every reissue has succeeded.
        """
        contract = get_option_contract(
            SPX_OPTION_SYMBOL, self._option_expiry, leg.strike, leg.right
        )
        req_id = int(self.md_manager.req_mkt_data(contract))
        old = self._option_leg_req.get(leg)
        if old is not None and old != req_id:
            self._option_req_ids.pop(old, None)
        self._option_leg_req[leg] = req_id
        self._option_req_ids[req_id] = leg
        return req_id

    def _option_rebind_leg(self, leg: LegKey, new_req_id: int) -> None:
        """The rebind hook: repoint the engine's leg → reqId map."""
        new_req_id = int(new_req_id)
        old = self._option_leg_req.get(leg)
        if old is not None and old != new_req_id:
            self._option_req_ids.pop(old, None)
        self._option_leg_req[leg] = new_req_id
        self._option_req_ids[new_req_id] = leg
        self._option_engine.rebind_leg(leg, new_req_id)

    def _option_cancel_leg(self, leg: LegKey) -> None:
        req_id = self._option_leg_req.pop(leg, None)
        if req_id is None:
            return
        self._option_req_ids.pop(req_id, None)
        self.sub_manager.unsubscribe(req_id)
        self.md_manager.cancel_mkt_data(req_id)

    def _option_cancel_pair(self, leg: LegKey) -> None:
        """A ``200`` dropped the pair for the session — release both its lines."""
        side = SIDE_CCS if leg.right == "C" else SIDE_PCS
        anchor = self._option_engine.anchor(side)
        if anchor is not None:
            for short, long in ladder_pairs(anchor, side):
                if (abs(float(leg.strike) - float(short)) < 1e-9
                        or abs(float(leg.strike) - float(long)) < 1e-9):
                    for strike in (short, long):
                        self._option_cancel_leg(
                            LegKey(right=leg.right, strike=float(strike))
                        )
                    return
        self._option_cancel_leg(leg)

    # ── Tick routing (quotes, greeks, spot) + coalescing ─────────────────

    def _on_option_tick_price(self, req_id: int, tick_type: int, price: float) -> None:
        """Route BID/ASK ticks to the engine's quote store, LAST to the spot."""
        leg = self._option_req_ids.get(req_id)
        if leg is not None:
            if tick_type not in (1, 2):
                return
            state = self._option_leg_quotes.setdefault(
                leg, {"bid": None, "ask": None, "bid_seen": False, "ask_seen": False}
            )
            if tick_type == 1:
                state["bid"], state["bid_seen"] = price, True
            else:
                state["ask"], state["ask_seen"] = price, True
            self._option_engine.on_quote(
                leg,
                state["bid"],
                state["ask"],
                state["bid_seen"],
                state["ask_seen"],
            )
            self._option_schedule_refresh()
            return
        if (self._option_spot_req_id is not None
                and req_id == self._option_spot_req_id
                and tick_type == 4):
            self._option_engine.on_spot(price)
            self._option_schedule_refresh()

    def _on_option_computation(self, req_id: int, tick_type: int,
                               delta, gamma) -> None:
        """Route one leg's option computation (greeks) to the engine."""
        leg = self._option_req_ids.get(req_id)
        if leg is None:
            return
        self._option_engine.on_greek(leg, tick_type, delta, gamma)
        self._option_schedule_refresh()

    def _option_schedule_refresh(self) -> None:
        """Coalesce a burst of ticks into ONE refresh per event-loop turn."""
        if self._option_refresh_pending or not self._option_active:
            return
        self._option_refresh_pending = True
        QTimer.singleShot(0, self._option_refresh)

    def _option_refresh(self) -> None:
        self._option_refresh_pending = False
        if not self._option_active:
            return
        self._option_refresh_count += 1
        self._option_finish_turn()

    # ── The 1 s cadence evaluation ───────────────────────────────────────

    def _on_option_eval_timeout(self) -> None:
        self._option_eval_step()

    def _option_eval_step(self, now: float | None = None) -> None:
        """One cadence turn: evaluate, drive the seed, apply, then render once."""
        if not self._option_active:
            return
        if self._option_cutoff_reached():
            self._option_enter_cutoff()
            return
        if self._option_engine.walk_frozen:
            # Disconnected: nothing moves and nothing is cancelled; the cells
            # keep their last values marked STALE.
            self._option_render()
            return
        now = float(time.monotonic() if now is None else now)
        self._option_sync_spot_source()
        if self._option_engine.seed_state().active and self._option_spot_needed():
            self._option_ensure_spot()
        self._option_absorb(self._option_engine.evaluate(now))
        # The seed advances in bounded units; the timer is its clock.
        for _ in range(64):
            if not self._option_engine.seed_state().active:
                break
            step = self._option_engine.seed_actions()
            self._option_absorb(step)
            if not (step.actions or step.subscribes or step.cancels
                    or step.spot_subscribe or step.spot_cancel
                    or step.messages):
                break
        seed_active = bool(self._option_engine.seed_state().active)
        if self._option_seed_was_active and not seed_active:
            # AC-D65.15: the dedicated spot line is cancelled when the seed
            # completes; the engine keeps its last price for ranking.
            self._option_cancel_spot()
        self._option_seed_was_active = seed_active
        self._option_finish_turn()

    def _option_absorb(self, acts) -> None:
        """Apply one plan: cancels BEFORE subscribes, then spot, then messages."""
        if acts is None:
            return
        for leg in getattr(acts, "cancels", ()) or ():
            self._option_cancel_leg(leg)
        for leg in getattr(acts, "subscribes", ()) or ():
            self._option_subscribe_leg(leg)
        if getattr(acts, "spot_cancel", False):
            self._option_cancel_spot()
        if (getattr(acts, "spot_subscribe", False)
                and self._option_spot_needed()
                and self._option_engine.seed_state().active):
            # AC-D65.15: the spot exists to centre the seed and is released when
            # the seed completes, so the engine's post-seed subscription wish is
            # not acted on (opening it now would undo that release).
            self._option_ensure_spot()
        if getattr(acts, "empty_state", None):
            # While the chain request is still in flight the engine's "no-0DTE"
            # read is just "no series yet" — never show the empty state early.
            # After a chain-discovery failure (Q-74) it is not an empty expiry
            # either: the failure's own state owns the label.
            if (self._option_chain_req_id is None
                    and self._option_chain_lookup_id is None
                    and not self._option_chain_error):
                self._option_empty_text = OPTION_NO_0DTE_TEXT
        for message in getattr(acts, "messages", ()) or ():
            self._option_status = message

    def _option_finish_turn(self) -> None:
        """Surface the turn's messages, render, then surface render-latched ones.

        ``rows()`` itself can latch a cause (a mixed-source pair), so the drain
        runs on both sides of the render — never a turn later.
        """
        if self._option_status is not None:
            self.option_spreads_panel.set_status(self._option_status)
            self._option_status = None
        self._option_render()
        latched = self._option_engine.take_messages()
        if latched:
            self.option_spreads_panel.set_status(latched[-1])

    # ── Rendering ────────────────────────────────────────────────────────

    def _option_render(self) -> None:
        """Render the engine's rows; absent cells stay empty (no value)."""
        panel = self.option_spreads_panel
        if not self._option_active:
            panel.apply_snapshot([], [])
            panel.set_empty_state(OPTION_EMPTY_TEXT)
            return
        rows = self._option_engine.rows()
        stale = self._option_engine.stale_legs()
        ccs_rows = rows.get(SIDE_CCS, [])
        pcs_rows = rows.get(SIDE_PCS, [])
        panel.apply_snapshot(
            [self._option_cells(row) for row in ccs_rows],
            [self._option_cells(row) for row in pcs_rows],
        )
        self._option_mark_stale(panel.ccs_table, ccs_rows, stale)
        self._option_mark_stale(panel.pcs_table, pcs_rows, stale)
        if ccs_rows or pcs_rows:
            panel.set_empty_state(None)
        elif self._option_empty_text:
            panel.set_empty_state(self._option_empty_text)

    @staticmethod
    def _option_cells(row) -> list:
        """One panel row: name, ASK, BID, Delta, Gamma — the owner's values."""
        return [
            row.display_name,
            format_ask(row.display_ask),
            format_bid(row.display_bid),
            format_delta(row.delta),
            format_gamma(row.gamma),
        ]

    def _option_mark_stale(self, table, rows, stale) -> None:
        """Mark every cell of a stale row STALE (the last value is kept)."""
        right = "C" if table is self.option_spreads_panel.ccs_table else "P"
        for index, row in enumerate(rows):
            legs = (
                LegKey(right=right, strike=float(row.short)),
                LegKey(right=right, strike=float(row.long)),
            )
            if not any(leg in stale for leg in legs):
                continue
            for column in range(table.columnCount()):
                item = table.item(index, column)
                if item is not None:
                    item.setToolTip("STALE")

    # ── Per-line error routing + the Target field ────────────────────────

    def _on_option_error(self, req_id: int, error_code: int,
                         error_string: str) -> bool:
        """Apply the option-owned error class; True when the reqId was ours.

        Option legs route to the engine's per-line classes (200/10197/354/162/
        other) and the spot line tolerates a refusal (tier 3c). Chain-discovery
        reqIds stay quiet. Everything else returns False so ``_on_error`` keeps
        its existing generic ``Error [code]`` line.
        """
        leg = self._option_req_ids.get(req_id)
        if leg is not None:
            self._option_engine.on_leg_error(leg, error_code)
            if int(error_code) == 200:
                self._option_cancel_pair(leg)
            self._option_finish_turn()
            return True
        if (self._option_spot_req_id is not None
                and req_id == self._option_spot_req_id):
            self._option_cancel_spot()
            self._option_finish_turn()
            return True
        if (self._option_chain_req_id is not None
                and req_id == self._option_chain_req_id):
            self._option_chain_req_id = None
            self._option_chain_error = True
            self._option_empty_text = OPTION_CHAIN_FAILED_EMPTY_STATE
            # Q-74: keep the evidence — the code is the only way to tell error
            # 200 from 354 from 10197 after the fact, and the empty label must
            # not claim an empty expiry the error cannot prove. One log line
            # per error: the reqId is no longer the chain id afterwards.
            _LOG.warning(
                "0DTE SPXW chain request %s failed: TWS error %s: %s",
                req_id, error_code, error_string,
            )
            self.option_spreads_panel.set_status(
                OPTION_CHAIN_FAILED_MESSAGE.format(code=int(error_code))
            )
            self._option_render()
            return True
        return req_id in self._option_quiet_ids

    def _on_option_target_committed(self, value: float) -> None:
        """One accepted Target edit: retarget, then re-evaluate at once."""
        try:
            self._option_engine.set_target(float(value))
        except ValueError:
            return
        self.option_spreads_panel.set_status("")
        if not self._option_active or self._option_cutoff:
            return
        # AC-D65.17: the accepted edit starts an immediate re-evaluation from
        # the settled window (one 5-point step toward the new minimiser).
        self._option_eval_step()

    # ── Stream health (D27.4) ───────────────────────────────────────────────

    def _update_stream_badge(self) -> None:
        """Refresh the persistent stream-health indicator (D27.4)."""
        h = self._stream_health
        if h is None:
            # No primary session (e.g. headless monitor only) — nothing to show.
            return
        if h.state == StreamState.EXHAUSTED:
            text, color = "● Stream stopped", "#f87171"
        elif h.state == StreamState.LIVE:
            text, color = "● Stream live", "#34d399"
        elif h.state == StreamState.FAILED:
            code = f" [{h.fail_code}]" if h.fail_code is not None else ""
            text, color = f"● Stream failed{code}", "#f87171"
        else:
            text, color = "○ Stream awaiting first bar", "#fbbf24"
        self.stream_badge.setText(text)
        self.stream_badge.setStyleSheet(f"color: {color};")

    def _on_rt_stream_error(self, session: TickerSession, code: int,
                            message: str) -> None:
        """D27.4: the live RT subscription failed — persist + backoff retry.

        D90: the retry budget is finite. The attempt past the cap ends in the
        terminal EXHAUSTED state — one status line, no schedule, and the
        sticky guard below means a late echo can neither resurrect a retry
        nor repeat that line.
        """
        if session.stream_health.state == StreamState.EXHAUSTED:
            # D90: only a reload/reconnect reset leaves the terminal state.
            return
        if not self._transport_ready():
            # AC-P28-03-4/ESC-135: a late error for a line the transport
            # already dropped must not spend the budget or speak. Returning
            # before ``mark_failed`` keeps the delay advance and the terminal
            # transition behind the same readiness term, so the terminal
            # state is structurally unreachable while disconnected — the
            # reconnect replay's reset is what re-arms anything.
            return
        session.stream_health.mark_failed(code, message)
        _LOG.warning("Realtime stream failed [%s]: %s", code, message)
        primary = session is self._primary_session
        # P33 (D116.1/S-P33-10): the bounded retry is scheduled for EVERY
        # session — a background stream that fails once must not go
        # silent-dead (a headless monitor would evaluate nothing). Only the
        # badge and the "retrying…"/terminal status lines are primary-only.
        if session.stream_health.retry_budget_spent:
            session.stream_health.mark_exhausted()
            if primary:
                self._update_stream_badge()
                self.status_bar.showMessage(
                    f"{session.symbol} — realtime stream stopped after "
                    f"{MAX_RETRY_ATTEMPTS} retries; reload the chart or wait "
                    "for a reconnect.",
                    15000,
                )
            return
        if primary:
            self._update_stream_badge()
            self.status_bar.showMessage(
                f"Realtime stream failed [{code}]: {message} — retrying…",
                15000,
            )
        self._schedule_rt_retry(session)

    def _schedule_rt_retry(self, session: TickerSession | None = None) -> None:
        """D27.4/S-P28-12/P33 (D116.1): schedule a backoff retry of the failed
        RT sub.

        A scheduled retry is never moved: restarting an active single-shot
        timer would starve it (an error storm arriving faster than the delay
        means the retry never fires), and counting the attempt again would
        inflate the budget. The pending timer already owns that one attempt.

        The primary session's retry rides the window-level timer exactly as
        before. A background (pop-out-only / headless-monitored) session gets
        its own bounded single-shot target, so every session retries without
        touching the primary's deadline.
        """
        if session is None:
            session = self._primary_session
        if session is None:
            return
        if session is self._primary_session:
            if self._rt_retry_timer.isActive():
                return
            delay_s = session.stream_health.next_retry_delay_s()
            self._rt_retry_timer.start(int(delay_s * 1000))
            return
        delay_s = session.stream_health.next_retry_delay_s()
        QTimer.singleShot(
            int(delay_s * 1000),
            lambda s=session: self._retry_session_rt(s),
        )

    def _retry_session_rt(self, session: TickerSession) -> None:
        """P33 (D116.1): the bounded retry for a non-primary session.

        Same shape as ``_retry_rt_subscribe`` (state- and transport-gated, one
        fresh subscribe, never a budget reset), but it never speaks: the badge
        and the retrying…/terminal lines stay primary-only.
        """
        if self._sessions.get(session.symbol.upper()) is not session:
            return
        health = session.stream_health
        if health.state != StreamState.FAILED:
            return
        if not self._transport_ready():
            return
        try:
            session.resubscribe_rt()
        except PacingExceeded as e:
            QTimer.singleShot(
                int(e.wait_seconds * 1000),
                lambda s=session: self._retry_session_rt(s),
            )
        except IBKRNotReady:
            return

    def _rearm_rt_recheck(self) -> None:
        """Re-arm the retry callback without spending a retry attempt.

        AC-P28-03-4/ESC-135: the transport cannot carry a request
        (disconnected, or the handshake is pending), so nothing may advance
        the ladder — no ``next_retry_delay_s()`` call. The callback re-checks
        readiness at ``_RT_RECHECK_MS``; only a ready transport reaches
        ``_schedule_rt_retry`` and spends an attempt, which is what keeps the
        terminal state unreachable while disconnected.
        """
        self._rt_retry_timer.start(_RT_RECHECK_MS)

    def _retry_rt_subscribe(self) -> None:
        """D27.4: re-issue the RT subscription after a backoff delay.

        No-op unless the failure is still current: a reload, a live bar or a
        terminal (EXHAUSTED) state moves the state off FAILED, which disarms
        this — EXHAUSTED can never retry, its recovery is the user's attach.

        AC-P28-03-4/ESC-135: a not-ready transport re-arms the readiness
        check at ``_RT_RECHECK_MS`` without touching the retry ladder; only
        the no-symbol case (a ready transport with nothing to subscribe)
        keeps the backoff schedule, which is the one allowed to spend.
        """
        health = self._stream_health
        if health is None or health.state != StreamState.FAILED:
            return
        if not self._transport_ready():
            # Still disconnected (or handshake-pending): keep checking, but
            # spend nothing — one attempt per re-arm is exactly the walk to
            # the terminal state that AC-P28-03-4 forbids.
            self._rearm_rt_recheck()
            return
        if not self._current_symbol:
            # No primary line to retry: keep backing off.
            self._schedule_rt_retry()
            return
        symbol = self._current_symbol
        session = self.get_or_create_session(symbol)
        # D28.2: the session drops the failed subscription and starts a fresh
        # one (sub_manager re-registration + reqId routing inside). Fix-B is
        # preserved: the retry path never resets the backoff counter.
        # D28.1: pacing-limited retry defers via singleShot — never sleep.
        try:
            session.resubscribe_rt()
        except PacingExceeded as e:
            self.status_bar.showMessage(
                f"Realtime pacing-limited, retrying in {e.wait_seconds:.0f}s…",
                15000,
            )
            QTimer.singleShot(
                int(e.wait_seconds * 1000), self._retry_rt_subscribe
            )
            return
        except IBKRNotReady:
            # S-P28-12 belt: the transport refused after all (a callback
            # queued before the drop stopped this timer). It cannot carry
            # the request, so re-enter the same not-ready path — re-check,
            # spend nothing — instead of escaping a Qt slot with an
            # exception or advancing a ladder the transport cannot use.
            self._rearm_rt_recheck()
            return
        self._update_stream_badge()
        self.status_bar.showMessage(
            f"{symbol} — realtime stream re-subscribed, awaiting first bar…",
            8000,
        )

    def _on_disconnected(self):
        self._ibkr_connected = False
        # AC-D98.1: a drop while a session exists opens an unmonitored
        # interval; a failed pre-handshake attempt does not (AR-P29-9).
        # The classification decides the UI, not the baseline.
        self.alarm_monitor.begin_outage()
        # P26/D71: invalidate a pending replay deferral. A callback scheduled
        # for this connection must not fire against a dead transport or a
        # later generation; the next connect schedules its own pass.
        self._replay_serial = int(getattr(self, "_replay_serial", 0)) + 1
        # D65/AC-D65.14 (iii): a transport drop freezes the walk and marks every
        # option cell STALE; nothing is cancelled and the engine adds no
        # reconnect mechanism of its own (``on_reconnected`` resumes it).
        if self._option_active and not self._option_cutoff:
            self._option_engine.on_disconnected()
            self._option_finish_turn()
        self.watchlist_panel.set_add_enabled(False)
        # D39.1: search disabled while disconnected (box greys out).
        self.watchlist_panel.set_search_enabled(False)
        self._symbol_search.set_connected(False)
        self._pending_search_select.clear()
        # D22 Phase 4: a transport drop invalidates every in-flight contract
        # lookup so none can resolve an add once (re)connected.
        self._contract_lookup.cancel_all()
        # D40: classify the drop. TWS-gone (nightly close) → the paused
        # monitoring state (badge + no evaluation); anything else keeps
        # the existing red "Disconnected" badge and fast D27 path.
        if self.ib_client.last_disconnect_class == DisconnectClass.TWS_GONE:
            self._enter_tws_paused_state()
        else:
            self.conn_badge.setText("● Disconnected")
            self.conn_badge.setStyleSheet("color: #f87171;")
        self.load_btn.setEnabled(False)
        # S-P28-1/S-P28-2: the drop owes the attach it invalidates. Mark the
        # current session whose in-flight load this drop killed BEFORE the
        # prime clear below removes the evidence — ``_attach_live_feed`` is
        # the only other setter of the flag, and a cleared backstop never
        # reaches it. The three terms are the decision: current (only this
        # session's prime would have attached), no live line (flagging a live
        # one would bump its holders a second time), in-flight (an armed
        # backstop, a prime reqId, or a deferred prime retry — the three
        # states that would have reached the attach on their own).
        for session in list(self._sessions.values()):
            if (session._rt_req_id is None
                    and session.symbol == self._current_symbol
                    and (session._prime_timer.isActive()
                         or session._prime_req_id is not None
                         or session._prime_retry_pending)):
                session._rt_attach_pending = True
            session._clear_prime_state()
        # A pre-drop retry deadline must not act on a post-drop transport —
        # the reconnect replay is what re-arms anything.
        self._rt_retry_timer.stop()
        # D16 / ESC-024: a transport drop must not strand an in-flight backfill
        # wave. Cancel every tracked reqId, advance the generation so late
        # responses are rejected, and finalise once so AC-D16.4's shortfall is
        # surfaced rather than leaving a silent hole. With no wave in flight this
        # is a no-op (no second finalise, no exception).
        # The stranded-wave path writes the AC-D16.4 shortfall message; only fall
        # back to the generic disconnected message when there was no wave.
        # D28.2: strand every session's in-flight wave on disconnect.
        stranded_any = False
        for session in list(self._sessions.values()):
            if self._finalize_stranded_history_wave(
                session, reason="Disconnected from IBKR"
            ):
                stranded_any = True
        if not stranded_any and not self._tws_paused:
            # D40: while TWS-gone the paused message (set by
            # _enter_tws_paused_state above) stays the visible cue.
            self.status_bar.showMessage("Disconnected from IBKR")
        # D22-08: an add that was mid-flight can never complete now — surface the
        # rejection last so it is the visible cue (AC-D22.8.4). Nothing is added,
        # subscribed or persisted.
        self._reject_pending_watchlist_adds()

    def _enter_tws_paused_state(self):
        """D40.2: TWS is gone — enter the paused-monitoring state.

        The AlarmMonitor marks every alarmed symbol paused (no
        evaluation, no triggers) and records pause-start per symbol for
        gap accounting. The connection badge shows the owner-approved
        wording — never a green "connected" appearance while paused.
        The client's backoff loop keeps running so the morning TWS
        login reconnects without an app restart.
        """
        self._tws_paused = True
        self.alarm_monitor.pause_all()
        self._update_conn_badge()
        self.status_bar.showMessage(
            "Monitoring paused — TWS disconnected", 15000
        )

    def _finalize_stranded_history_wave(
        self, session: TickerSession, reason: str = ""
    ) -> bool:
        """Drop and finalise an in-flight backfill wave that can no longer complete.

        Used by ``_on_disconnected`` and the wave watchdog. Returns True when a
        wave was actually stranded and finalised, False when there was nothing to
        do — so callers never run ``_finalize_history_wave`` twice and never
        fabricate a bar. Cancels every tracked reqId, stops the continuation
        timer, drops the queued plans, advances the generation so late
        responses for pre-drop reqIds are rejected, then finalises exactly
        once through ``_finalize_history_wave`` so AC-D16.4's shortfall is surfaced.
        """
        # P15-T2 (S-P15-2): a queue-only wave still owns the armed T0+10 s
        # expiry — the per-load budget may have left plans queued with no
        # reqId issued yet. Stranding covers queued plans too, so a disconnect
        # at any instant disarms the expiry (via finalize -> clear) and the
        # expiry can never fire on the dead wave.
        if not session._history_req_ids and not session._wave_plan_queue:
            return False
        session._cancel_history_requests()
        # P7-W2 (S-P7-3): a finalised wave can never resume — stop the
        # continuation timer and drop the queued plans, so no further chunk
        # issues and no second finalise can occur afterwards. (Late end
        # markers are already fenced by the generation advance below, and a
        # late timer tick finds an empty queue and no-ops.)
        session._wave_continue_timer.stop()
        session._wave_plan_queue.clear()
        # Advance the generation: any late historical_bar / historical_data_end
        # for a pre-drop reqId now fails _history_event_accepted and can neither
        # accumulate bars nor finalise the wave a second time.
        session._history_generation += 1
        # Make the cause live for the shortfall diagnostics. Held on the
        # session (rather than passed as an argument) so ``_finalize_history_wave``
        # keeps its contract for normal-path callers and spies; the real
        # finaliser reads and clears it. Empty for a normal finalise.
        session._history_stranded_reason = reason
        self._finalize_history_wave(session)
        return True

    def _on_session_history_wave_timeout(self, session: TickerSession) -> None:
        """Watchdog: a wave that never yields historical_data_end is bounded.

        ESC-024: a request that never ends must not strand the wave forever. The
        stalled wave is finalised through the same path as a disconnect (cancel
        remaining reqIds, stop the continuation timer, clear the plan queue,
        advance the generation, surface the shortfall once).

        P26/D72: a cap-yielded queue with nothing in flight is healthy work,
        not a stall — the session has already settled its bound, so this is
        only the belt-and-braces guard. It lives HERE and only here: the
        disconnect path (``_finalize_stranded_history_wave``) still strands
        and drops a parked queue, because a dead transport cannot resume it.

        P26/D76: when the wave was deferred on a readiness episode, the
        finalise reason names the transport instead of the generic timeout.
        """
        if session._wave_parked and not session._history_req_ids:
            return
        if session._wave_deferral_reason:
            reason = session._wave_deferral_reason
        else:
            reason = "Historical backfill timed out"
        self._finalize_stranded_history_wave(session, reason=reason)

    def _on_error(self, reqId: int, errorCode: int, errorString: str):
        if self._closing:
            return  # D28.5: teardown never touches cleared widgets.
        # P17-T3 (S-P17-3): a cancel acknowledgement for a cancel-tagged
        # (superseded) reqId is the expected TWS echo of our own cancel —
        # debug-level only, never a user-facing error, no shortfall entry,
        # no pacing event. Generalised beyond the named 162: any inventoried
        # historical-request code on a superseded reqId classifies this way.
        # An error on any other (fresh) reqId keeps the existing warning +
        # status-bar + retry path.
        if (errorCode in _SUPERSEDED_HISTORICAL_ACK_CODES
                and self._is_superseded_history_req(reqId)):
            _LOG.debug(
                "Historical request %s superseded by cancel; "
                "%s acknowledgement ignored (no status-bar error).",
                reqId, errorCode,
            )
            return
        # D65/AC-D65.14 (vi): option-owned reqIds never reach the generic
        # ``Error [code]`` line — the pair's own error class owns the state and
        # the one message (SPXW chain-discovery reqIds stay quiet too).
        if self._on_option_error(reqId, errorCode, errorString):
            return
        # P31 (D107/S-P31-7): a tick-line reqId is silence, not a chart
        # error. The bars are the floor; a dead tick line degrades to today's
        # cadence, so no status line, no retry, no shortfall entry.
        if reqId in self._tick_req_to_session:
            _LOG.debug(
                "Tick line %s error [%s]: %s (no status line)",
                reqId, errorCode, errorString,
            )
            return
        # D28.2: session-owned reqIds (RT, priming, wave members) route via
        # the table; the session owns the priming/wave/error semantics.
        session = self._session_for_req_id(reqId)
        if session is not None:
            if reqId == session.rt_req_id:
                # D27.4: an error on the live RT subscription marks the
                # stream failed (persistent indicator + backoff retry).
                self._on_rt_stream_error(
                    session, errorCode, errorString
                )
                return
            session.on_historical_error(reqId, errorCode, errorString)
            # P14-W1 (S-P14-1): a failed wave member is a wave event too.
            self._refresh_backfill_indicator(session)
            # P19-T2 (D56.3): a wave-terminating error already surfaced its
            # terminal message via finalization (shortfall / failed-requests)
            # — do not overwrite it with the transient error line. While the
            # wave is still alive the error line stands (no terminal message
            # was shown for it yet).
            if session._history_req_ids or session._wave_plan_queue:
                self.status_bar.showMessage(
                    f"Error [{errorCode}]: {errorString}", 8000
                )
            return
        self.status_bar.showMessage(f"Error [{errorCode}]: {errorString}", 8000)

    def _is_superseded_history_req(self, req_id: int) -> bool:
        """True when a session cancel-tagged req_id (its inventoried-code
        error is a superseded ack).

        P7-W1 (S-P7-2): the reqId is already unregistered from the routing
        table by the cancel, so the check reads the cancel tags instead:
        live sessions carry their own, and torn-down sessions merged theirs
        into the window set on teardown. Errors are rare; the scan cost is
        negligible. P17-T3 (S-P17-3): generalised beyond the named 162 to
        every inventoried historical-request code.
        """
        if req_id in self._superseded_history_reqs:
            return True
        return any(
            session.is_superseded(req_id)
            for session in self._sessions.values()
        )

    # ── Chart loading ─────────────────────────────────────────────────────────

    def load_chart(self, symbol=None, timeframe=None, extended_hours=None):
        # D28.2: parameterised — pop-outs, the alarm monitor and tests call
        # with explicit values; the toolbar path falls back to the widgets.
        if symbol is None:
            symbol = self.symbol_input.text().strip().upper()
        else:
            symbol = symbol.strip().upper()
        if timeframe is None:
            timeframe = self.tf_combo.currentText()
        if extended_hours is None:
            extended_hours = self.ext_hours_btn.isChecked()
        if not symbol:
            self.status_bar.showMessage("Enter a symbol first.", 3000)
            return
        # S-P8-4 / D48.4: daily-and-coarser loads use one canonical
        # full-session mode (ETH) for the cache read/write, the planner call,
        # the wave, and the prime below — the RTH/ETH toggle then converges
        # with identical bars from one shared cache, and a cached toggle
        # reload is a pure cache hit (no extra historical requests).
        if is_daily_or_coarser(timeframe):
            extended_hours = True
        # S-P20-4: futures-root loads run the canonical full-session mode
        # (ETH) for the cache read/write, planner call, wave, and prime
        # below — a near-24 h session has no meaningful RTH/ETH split, so
        # the toggle converges with identical as-is-ET bars from one shared
        # cache, and a cached toggle reload is a pure cache hit. The
        # canonical owner is this load path; TickerSession only consumes the
        # mode it is given (never re-decides it). The empty-symbol guard
        # above owns this hunk: is_futures_root splits on whitespace, so an
        # empty symbol would raise IndexError before the honest refuse.
        if is_futures_root(symbol):
            extended_hours = True

        # S-P20-3 (DG113) probe-first seam: an unknown symbol (no IND/FUT
        # row, STK-charset miss — ``get_contract_for_symbol`` returns None)
        # resolves live via exactly one paced ``reqContractDetails`` BEFORE
        # any prime/wave/realtime leg issues. The legs run only from the
        # probe result (adopt-on-ok, honest refuse otherwise — see
        # ``_on_probe_lookup_finished``), so an unfillable symbol can never
        # accrue prime+wave+dead-realtime waste.
        contract = get_contract_for_symbol(symbol)
        if contract is None:
            self._start_probe_load(symbol, timeframe, extended_hours)
            return

        self._load_chart_resolved(symbol, timeframe, extended_hours, contract)

    def _start_probe_load(
        self, symbol: str, timeframe: str, extended_hours: bool
    ) -> None:
        """Issue the single Q99 probe for an unknown symbol's deferred load.

        Exactly one ``ContractLookupService.request`` (paced, 5 s bound,
        exactly-once) carrying the bare ``get_probe_contract`` — no
        secType/exchange assumption. The (symbol, timeframe, extended_hours)
        triple is parked in ``_pending_probes`` for the result slot; a
        pacing-limited probe refuses honestly here (status message, nothing
        persisted, zero leg reqIds) rather than queuing a retry.
        """
        try:
            req_id = self._contract_lookup.request(
                symbol, get_probe_contract(symbol)
            )
        except (PacingExceeded, IBKRNotReady) as e:
            wait = getattr(e, "wait_seconds", None)
            hint = f" (retry in {wait:.0f}s)" if wait else ""
            self.status_bar.showMessage(
                f"Could not resolve {symbol}: lookup pacing-limited{hint} "
                "— load refused, nothing requested.",
                8000,
            )
            return
        self._pending_probes[req_id] = (symbol, timeframe, extended_hours)
        self.status_bar.showMessage(f"Resolving {symbol}…", 3000)

    def _on_probe_lookup_finished(
        self, request_id: int, symbol: str, ok: bool, reason: str
    ) -> None:
        """Apply a Q99 probe result: adopt-on-ok, honest refuse otherwise.

        ok=True → the load proceeds with the first returned
        ``ContractDetails`` payload's contract (``take_details``) for this
        load only; nothing is persisted. ok=False/timeout (or a payload
        without a contract) → the load refuses with a status message,
        persists nothing, and issues zero prime/wave/realtime reqIds.
        """
        pending = self._pending_probes.pop(request_id, None)
        if pending is None:
            return  # late / unknown — never mutate state
        sym, timeframe, extended_hours = pending
        if not ok:
            self.status_bar.showMessage(
                f"Could not resolve {sym}: {reason or 'contract not found'} "
                "— load refused, nothing requested.",
                8000,
            )
            return
        details = self._contract_lookup.take_details(request_id)
        contract = (
            getattr(details, "contract", None)
            if details is not None else None
        )
        if contract is None:
            self.status_bar.showMessage(
                f"Could not resolve {sym}: no contract details "
                "— load refused, nothing requested.",
                8000,
            )
            return
        self._load_chart_resolved(sym, timeframe, extended_hours, contract)

    def _load_chart_resolved(
        self, symbol: str, timeframe: str, extended_hours: bool, contract
    ) -> None:
        """Chart-load body for an already-resolved contract.

        ``load_chart`` resolves table symbols inline and unknown symbols via
        the probe seam; both converge here so the legs (planner consult,
        wave issuance, prime, realtime attach) run exactly once per load
        against one contract — table row or adopted probe payload.
        """
        # D28.2: move the primary view to the symbol's session. The old
        # session loses the primary's RT hold and view; it tears down when
        # orphaned (no views and not monitored).
        new_session = self.get_or_create_session(symbol)
        old_session = self._primary_session
        # P7-W1 (S-P7-2): same-chart reload coalescing. An in-flight wave
        # for the identical (symbol, timeframe, ext-hours) triple continues
        # untouched — no cancel, no generation advance, no re-spend for data
        # already in flight. Any change of the triple is a genuine new wave
        # and falls through to the cancel+generation block below exactly as
        # before. ``_current_*`` still hold the previous load here.
        # P26/D72/D75: a cap-parked queue qualifies too — the queue itself
        # (not a replan) is the resume, so a parked wave is never stranded by
        # the next load of the identical chart.
        if (
            (
                bool(new_session._history_req_ids)
                or bool(new_session._wave_plan_queue)
            )
            and symbol == self._current_symbol
            and timeframe == self._current_tf
            and extended_hours == new_session._wave_extended_hours
        ):
            _LOG.debug(
                "Reload of %s [%s] coalesced into the running wave "
                "(%d in-flight request(s), %d queued); no cancel, no "
                "re-spend.",
                symbol, timeframe,
                len(new_session._history_req_ids),
                len(new_session._wave_plan_queue),
            )
            self.status_bar.showMessage(
                f"{symbol} — already backfilling; reload coalesced into "
                "the running wave…",
                4000,
            )
            # P26/D72/D75: a parked wave resumes from its own queue — oldest
            # plan first, no cancel, no generation advance, no replan. The
            # queue's identity and contents are untouched (the gate above
            # only reads them); the resume spends a fresh per-load allowance
            # and bounds the resumed work again. An in-flight wave keeps the
            # no-op coalesce below.
            if new_session._wave_parked and not new_session._history_req_ids:
                new_session._wave_issued_this_load = 0
                new_session._wave_parked = False
                new_session._arm_history_wave_watchdog()
                new_session._issue_wave_chunks()
            # P14-W2 (S-P14-2): coalesced keep — the running indicator stays
            # up with its elapsed baseline unreset (no cancel, no new stamp;
            # the refresh below is a pure read of the running baseline).
            self._refresh_backfill_indicator(new_session)
            # P33 (D116.3/S-P33-10): a terminal stream with no live line is
            # recovered by the coalesced reload through the ordinary attach
            # path — still cancelling nothing, re-planning nothing and issuing
            # no wave request. (With the latch set, the attach path recovers
            # in place without adding a hold; with it unset it takes the
            # ordinary first hold.)
            if (
                new_session._rt_req_id is None
                and new_session.stream_health.state in (
                    StreamState.FAILED,
                    StreamState.EXHAUSTED,
                )
            ):
                self._attach_live_feed(
                    symbol,
                    new_session._wave_contract
                    or get_contract_for_symbol(symbol),
                )
            return
        if old_session is not None and old_session is not new_session:
            # P33 (D112.1/D112.3/S-P33-9): the switch-away release is licensed
            # by the latch. A load that exited on a no-hold path (contract
            # rejected, transport not ready, PacingExceeded) never acquired
            # this window's hold, so it must not release another owner's —
            # e.g. a pop-out's line on a deferred main attach.
            if self._rt_hold_acquired:
                self._rt_hold_acquired = False
                old_session.release_rt()
            old_session.detach_view(self.chart_panel)
        # D27.9: a previous load's priming is stale now — its late responses
        # are ignored (reqId no longer matches) and the timer is disarmed.
        # D28.2: priming lives on the session.
        # P33/D128 (S-P33-8): the supersede path retires the request — routing
        # unregistered and one guarded cancel issued before the id is cleared.
        new_session._retire_prime_request()
        new_session._prime_symbol = ""
        new_session._prime_timer.stop()

        self._current_symbol = symbol
        self._current_tf = timeframe

        # D16: cancel any in-flight backfill wave from the previous load and
        # advance the generation so its late responses cannot mix series.
        # D28.2: the wave lives on the session now.
        new_session._disarm_history_wave_watchdog()
        # P7-W1 (S-P7-1/S-P7-2): the previous load may have yielded at the
        # per-load cap with fetched-but-unfinalized bars still behind it.
        # Flush them to the mode-scoped cache BEFORE cancelling, so the
        # replan below resumes from the persisted depth (oldest-first,
        # monotonic) instead of re-requesting — a reload resumes the wave,
        # never restarts it. Uses the previous load's mode (set below).
        new_session.flush_pending_bars()
        new_session._cancel_history_requests()
        # P26/D72/D75: a genuine triple change abandons the previous wave's
        # queue — it belongs to the old triple and must never issue under the
        # new one. (The coalesce gate above already kept a same-triple queue.)
        new_session._wave_plan_queue.clear()
        new_session._wave_continue_timer.stop()
        new_session._history_generation += 1
        new_session._backfill_failed_req_ids = set()
        new_session._backfill_missing_spans = []
        # P14-W1: the previous wave (if any) is cancelled here — its
        # indicator state dies with it; a new wave below raises afresh.
        # P14-W2: clear only when the indicator is live — a symbol switch
        # already cleared it via the old session's teardown above, and a
        # second clear would break the exactly-once terminal-path contract.
        if (
            self._backfill_state is not None
            or self._backfill_wave_start is not None
        ):
            self.clear_backfill_indicator()
        new_session._wave_timeframe = timeframe
        # D42/S19 (ESC-049): establish the session's mode from THIS load before
        # the initial cached ``set_bars`` below. ``queue_wave_plans`` was the
        # only setter, so a load that issues NO wave left the mode at its
        # default (RTH) and capped an ETH series at the RTH budget — breaching
        # AC-D16.8's in-memory depth on the no-wave path, and carrying a stale
        # mode across loads. Setting it here makes ``set_bars``/``_append_bar``
        # (and the D39 baseline preload) derive their cap from the CURRENT
        # load's mode; ``queue_wave_plans`` may keep setting it.
        new_session._wave_extended_hours = extended_hours

        # Wire the primary view to the session (idempotent on same session).
        self._set_primary_session(new_session)

        self.chart_panel.set_symbol(symbol)
        self.chart_panel.set_timeframe(timeframe)
        self.chart_panel.set_extended_hours(extended_hours)
        # D28.2: drawings + studies live on the session; the session fans out
        # to attached views (the primary chart here; 3c pop-outs read-only).
        new_session.reload_drawings()
        new_session.sync_drawings_to_views()
        # Keep the active draw group valid for the new symbol's groups.
        groups = DrawingStore.groups_for_symbol(symbol)
        if self._active_draw_group_id not in {g.id for g in groups}:
            self._active_draw_group_id = None
        self._apply_active_draw_group()
        self._refresh_drawing_groups(symbol)
        new_session.set_studies(self._load_studies_for_symbol(symbol))

        # D28.2: per-load data-plane reset lives on the session now (fresh
        # aggregator, rt_seen=False, alarms reloaded from the store).
        new_session.prepare_load(timeframe)
        self._refresh_alarm_badge()
        # Register the primary view (sync=False — the set_bars below drives
        # the initial render through bars_refreshed).
        new_session.attach_view(self.chart_panel, timeframe, sync=False)

        # Step 1: Show cached bars immediately (session-owned, capped).
        # D42/S19: the read is scoped to the load's mode (AC-D16.9), so an
        # RTH load never sees ETH rows and vice versa.
        cached = BarCache.get_bars(symbol, timeframe, ext_hours=extended_hours)
        new_session.last_chart_price = cached[-1].close if cached else None
        new_session.set_bars(timeframe, cached)  # emits bars_refreshed → renders
        if cached:
            self.status_bar.showMessage(
                f"{symbol} — {len(cached)} cached bars. Fetching delta…"
            )

        # Step 2: Plan the backfill. The pure planner (services.backfill_service)
        # decides which trading sessions are missing and how to chunk them; the
        # window only issues one historical request per plan and correlates the
        # returned reqIds. market_data.py's signature is unchanged — each chunk
        # rides the existing endDateTime parameter.
        now_ts = self._now_ts()
        cached_ts = [b.ts for b in cached]
        # D27.7: bar-level gap detection uses the load's ext-hours toggle so
        # the session window matches what the wave fetches.
        # D42/S17+S19: the planner is always consulted (the `if cached else []`
        # guard is bypassed) and is asked for the backwards depth floor
        # (`min_sessions`), in the load's mode. The planner gates the floor on
        # intraday timeframes, and covers an empty cache as one floor span — so
        # the former empty-cache single-window branch is removed (it would
        # otherwise duplicate/override the floor span).
        min_sessions = settings.MIN_INTRADAY_SESSIONS
        missing_spans = find_missing_spans(
            cached_ts, now_ts, timeframe,
            ext_hours=extended_hours,
            min_sessions=min_sessions,
            is_futures=is_futures_root(symbol),
        )
        plans = plan_requests(missing_spans, timeframe)
        new_session._backfill_missing_spans = list(missing_spans)

        if plans:
            # P7-W1 (S-P7-1): the session issues at most
            # floor(MAX_HISTORICAL_PER_600S/4) per load and leaves the
            # remainder queued; later loads resume oldest-first from the
            # persisted cache (non-blocking — never sleeps, never storms
            # TWS with 162s).
            new_session.queue_wave_plans(
                plans, contract, timeframe, extended_hours,
            )
            self.status_bar.showMessage(
                f"{symbol} — backfilling {len(plans)} historical chunk(s)…"
            )
            # P14-W1 (S-P14-1): raise the permanent indicator for the wave
            # just issued (queue-only waves included — the refresh below
            # reads in-flight AND queued counts from session state).
            self._raise_backfill_indicator(new_session)
        else:
            # D53.3 (S-P14-3): only claim a current cache when the planner
            # reports zero missing spans for this triple AND no wave is in
            # flight. Otherwise report the honest bare count — never a
            # freshness claim. (The stranded end state keeps the verbatim
            # AC-D16.4 shortfall in _finalize_history_wave.)
            if self._is_cache_current(symbol, timeframe, extended_hours):
                self.status_bar.showMessage(
                    f"{symbol} — {len(cached)} cached bars. Cache current."
                )
            else:
                self.status_bar.showMessage(
                    f"{symbol} — {len(cached)} cached bars."
                )

        # ESC-024: bound the wave — a request that never yields an end marker
        # must not strand the chart indefinitely.
        if new_session._history_req_ids:
            new_session._arm_history_wave_watchdog()

        # Step 3: prime the aggregator, then attach the live feed.
        # D27.9: replay trailing 5-sec history through the fresh aggregator
        # before the live feed attaches, so the forming candle's OHLCV isn't
        # fabricated from the first live tick. Attaches immediately when
        # there is nothing to prime (period boundary / 5-sec timeframe).
        # D28.2: priming lives on the session now.
        if not new_session.prime_aggregator(
            contract, timeframe, self._now_ts(), extended_hours
        ):
            self._attach_live_feed(symbol, contract)

    def _transport_ready(self) -> bool:
        """True when the transport can carry a new realtime line.

        This is the ONLY window-side readiness predicate for the realtime
        attach. In production the two terms agree: ``_ibkr_connected`` is
        set from the client's ``connected`` signal, which is emitted only
        from ``nextValidId``, and ``api_ready`` is the client's handshake
        flag. It does not replace the direct ``_ibkr_connected`` reads in
        the search, watchlist-add, option and backfill gates.
        """
        return bool(
            self._ibkr_connected
            and getattr(self.ib_client, "api_ready", True)
        )

    def _attach_live_feed(self, symbol: str, contract) -> None:
        """Start the real-time bar stream (+ DOM). Step 3 of load_chart."""
        # D28.2: the session owns the RT subscription (refcounted). The
        # sub_manager type-tagged registration, reqId routing table, and
        # stream-health transition all happen inside the session.
        # D28.1: pacing-limited subscribes defer via singleShot — never sleep.
        # S-P20-3: a 200-rejected contract never attaches realtime (no dead
        # realtime reqIds on an unfillable contract).
        session = self.get_or_create_session(symbol)
        if session._contract_rejected_200:
            return
        # S-P28-1: nothing attaches on a not-ready transport. The refusal is
        # remembered on the session — no singleShot and no status line; the
        # reconnect path owns the retry, and the refusal costs no reqId.
        if not self._transport_ready():
            session._rt_attach_pending = True
            return
        # P33 (D112.5/D117.1/S-P33-9): one hold per session tenure. Once this
        # window's attach returned, a reload of the same tenure neither
        # re-attaches nor adds a hold. A terminal (FAILED/EXHAUSTED) stream is
        # the one exception — the reload recovers it in place (D116.2/.3)
        # without acquiring a second hold. The derived tick line is still
        # re-assessed (D107's lease follows the hold, not a new subscribe).
        if getattr(self, "_rt_hold_acquired", False):
            primary = getattr(self, "_primary_session", None)
            if primary is None or primary is session:
                if session.stream_health.state in (
                    StreamState.FAILED,
                    StreamState.EXHAUSTED,
                ):
                    self._recover_rt_in_place(symbol, contract)
                else:
                    session._sync_tick_line()
                return
        try:
            session.ensure_rt_subscribed()
        except PacingExceeded as e:
            self.status_bar.showMessage(
                f"Realtime pacing-limited, retrying in {e.wait_seconds:.0f}s…",
                15000,
            )
            QTimer.singleShot(
                int(e.wait_seconds * 1000),
                lambda: self._retry_attach_live_feed(symbol, contract),
            )
            return
        # P33 (D112.1/S-P33-9): the latch is set ONLY on the path where
        # ``ensure_rt_subscribed()`` returned — never on a no-hold exit.
        self._rt_hold_acquired = True
        # S-P28-1: the owed attach has been paid.
        session._rt_attach_pending = False
        # D27.4: new subscription -> awaiting first bar; disarm any retry
        # timer left over from a previous load/failure.
        self._rt_retry_timer.stop()
        self._update_stream_badge()

    def _recover_rt_in_place(self, symbol: str, contract) -> None:
        """P33 (D116.2/.3): recover a terminal stream without a new hold.

        The window already owns the tenure's one hold, so this is the
        ``ensure_rt_subscribed`` recovery mechanics minus the refcount bump:
        drop the dead line and issue one fresh subscribe with the budget
        reset. Used by a same-tenure reload (the coalesced branch calls the
        attach path; a plain reload reaches ``_attach_live_feed`` the same
        way).
        """
        session = self.get_or_create_session(symbol)
        try:
            session._unsubscribe_rt()
            session._subscribe_rt(reset_backoff=True)
        except PacingExceeded as e:
            self.status_bar.showMessage(
                f"Realtime pacing-limited, retrying in {e.wait_seconds:.0f}s…",
                15000,
            )
            QTimer.singleShot(
                int(e.wait_seconds * 1000),
                lambda: self._retry_attach_live_feed(symbol, contract),
            )
            return
        session._rt_attach_pending = False
        self._rt_retry_timer.stop()
        self._update_stream_badge()

    def _retry_attach_live_feed(self, symbol: str, contract) -> None:
        """D28.1: pacing-deferred live-feed attach. Skips if the user moved on
        to another symbol while the retry was pending."""
        if self._current_symbol != symbol:
            return
        self._attach_live_feed(symbol, contract)


    def _attach_live_feed_if_current(self, session: TickerSession) -> None:
        """Attach the live feed for the primed session if still current."""
        if session.symbol != self._current_symbol:
            return
        # S-P20-3: never attach realtime to a 200-rejected contract. An
        # adopted probe contract (per-load, never persisted) drives the
        # attach exactly like the wave legs — the freshly resolved symbol
        # has no table row for ``get_contract_for_symbol`` to return.
        if session._contract_rejected_200:
            return
        self._attach_live_feed(
            session.symbol,
            session._wave_contract or get_contract_for_symbol(session.symbol),
        )

    def _attach_deferred_rt_feeds(self) -> None:
        """Attach the live feeds a not-ready transport refused, once.

        Consumes each session's ``_rt_attach_pending`` (cleared before the
        attempt, so a refusal by the gate re-arms it for the next connect).
        Called from ``_on_connected`` right after the replay: the replay
        only re-issues registered lines, and a refused attach registered
        nothing — without this pass the chart would stay feedless after a
        reconnect (R175).
        """
        for session in list(self._sessions.values()):
            if not session._rt_attach_pending:
                continue
            session._rt_attach_pending = False
            if session._contract_rejected_200:
                continue
            self._attach_live_feed(
                session.symbol,
                session._wave_contract or get_contract_for_symbol(session.symbol),
            )

    def _now_ts(self) -> int:
        """Wall-clock epoch seconds; a seam for deterministic load-path tests."""
        return int(time.time())

    # ── P14-W1 (S-P14-1): persistent backfill-state indicator ──────────────

    def set_backfill_state(self, in_flight: int, queued: int,
                           elapsed_s: float, req_ids: list[int]) -> None:
        """Report wave state on the permanent indicator.

        Never a showMessage caller: the transient message slot is untouched.
        """
        req_ids = list(req_ids)
        self._backfill_state = {
            "in_flight": int(in_flight),
            "queued": int(queued),
            "elapsed_s": float(elapsed_s),
            "req_ids": req_ids,
            # P17-T4 (S-P17-6): retry marker alongside the existing keys.
            # Latched, not live: set only while a retry is in flight (see
            # _refresh_backfill_indicator), cleared only by the terminal
            # clear. Elapsed stays the wave-baseline read it always was —
            # a retry never resets _backfill_wave_start.
            "retry": bool(self._backfill_retry_in_flight),
            "retry_req_ids": list(self._backfill_retry_req_ids),
        }
        # P15-W3 (S-P15-3): the explicit partial-vs-complete distinction
        # lives here — no new surface, no D53 copy rewrite. The latch is
        # set only by the missed-expiry path and cleared only by the
        # terminal clear, so every refresh of a post-expiry wave keeps the
        # marker until the wave terminates; a wave complete by the bound
        # never latches and keeps the exact D53 wording.
        # P17-T4 (S-P17-6): the same latch pattern for the retry marker —
        # set only while a retry is in flight, cleared only terminally.
        markers = []
        if self._backfill_expiry_missed:
            markers.append("partial")
        if self._backfill_retry_in_flight:
            markers.append("retry")
        # P26/D72 (A227/DG130): one added word on the existing label — the
        # park is visible without a new widget, a new window or a new surface.
        if self._backfill_parked:
            markers.append("parked")
        label = "Backfill" + (
            f" ({', '.join(markers)})" if markers else ""
        )
        self._backfill_indicator.setText(
            f"{label}: {int(in_flight)} in flight, {int(queued)} queued, "
            f"{float(elapsed_s):.1f}s, reqIds={req_ids}"
        )

    def clear_backfill_indicator(self) -> None:
        """Return the indicator to idle (terminal wave paths only).

        Clears the MainWindow-local wave-start baseline with it. Session
        wave state itself is never touched here.
        """
        # P15-W1 (S-P15-1): every terminal path funnels through here (normal
        # completion and stranded finalization via _finalize_history_wave,
        # the load-path cancel, disconnect, teardown) — so stopping the
        # single-shot expiry here disarms it exactly once per dead wave and
        # it can never fire afterwards.
        self._backfill_expiry_timer.stop()
        self._backfill_wave_start = None
        self._backfill_state = None
        # P15-W3 (S-P15-3): the miss latch dies with the wave (terminal
        # paths only) — the idle line itself is unchanged.
        self._backfill_expiry_missed = False
        # P17-T4 (S-P17-6): the retry latch dies with the wave (terminal
        # paths only) — the idle line itself is unchanged.
        self._backfill_retry_in_flight = False
        self._backfill_retry_req_ids = []
        # P26/D72: the parked marker dies with the wave on every terminal
        # path (the idle line itself is unchanged).
        self._backfill_parked = False
        self._backfill_indicator.setText("Backfill: idle")

    def _raise_backfill_indicator(self, session: TickerSession) -> None:
        """Raise the indicator for a newly issued wave (queue-only included).

        The elapsed baseline is MainWindow-local, stamped once when the
        wave raises, and never reset by refreshes or a coalesced keep.
        """
        if self._backfill_wave_start is None:
            self._backfill_wave_start = time.time()
        # P15-W1 (S-P15-1): arm the single-shot T0+10 s expiry for the wave
        # just raised. A coalesced same-triple keep never reaches here
        # (Branch-A early-returns in load_chart), so the original T0 is never
        # extended; a new wave re-arms after the old wave's clear disarmed.
        self._backfill_expiry_timer.start(_BACKFILL_EXPIRY_BOUND_MS)
        self._refresh_backfill_indicator(session)

    def _refresh_backfill_indicator(self, session: TickerSession) -> None:
        """Refresh the indicator from live session wave state.

        Elapsed is a pure read of the MainWindow-local wave-start baseline;
        counts and reqIds are pure reads of session wave state.
        """
        if self._backfill_wave_start is None:
            # A refresh racing a terminal clear (the last chunk finalises
            # synchronously inside on_historical_data_end) must not resurrect
            # the indicator: with nothing in flight or queued, stay idle.
            if not session._history_req_ids and not session._wave_plan_queue:
                return
            self._backfill_wave_start = time.time()
        elapsed = time.time() - self._backfill_wave_start
        # P17-T4 (S-P17-6): latch the retry marker the first instant a
        # retried plan is observed still in flight. Both retry axes record
        # the plan in the shared _retried_plans allowance (silence re-issue
        # and 162 re-issue), so a live reqId whose plan is in that set is a
        # retry in flight. Latched, never re-derived off: only the terminal
        # clear drops it. Elapsed is untouched — still the pure read of the
        # wave baseline above, never reset by the retry.
        retry_ids = sorted(
            req_id for req_id in session._history_req_ids
            if session._req_to_plan.get(req_id) in session._retried_plans
        )
        if retry_ids:
            self._backfill_retry_in_flight = True
            self._backfill_retry_req_ids = retry_ids
        # P26/D72: the park is derived, never latched by a caller — a
        # cap-yielded queue with nothing in flight is the parked state; one
        # with members outstanding is still "in flight" until the last ends.
        self._backfill_parked = bool(
            session._wave_parked and not session._history_req_ids
        )
        self.set_backfill_state(
            len(session._history_req_ids),
            len(session._wave_plan_queue),
            elapsed,
            sorted(session._history_req_ids),
        )

    def _on_backfill_expiry(self) -> None:
        """P15-W1 (S-P15-1): single-shot T0+10 s expiry verdict (D54.1).

        Armed once per wave at raise for T0+10 s from the stamped-once
        ``_backfill_wave_start`` baseline; disarmed on every terminal path
        via ``clear_backfill_indicator``. Acts only when the wave is still
        incomplete (tracked reqIds or queued plans remain): whatever bars
        have arrived are rendered and the verbatim AC-D16.4 shortfall for
        the missing remainder is surfaced (Q81 default (a) — never blank
        when data exists; with zero arrived bars the shortfall lists every
        missing trading day). A wave that completed at or before T0+10.0 s
        owns the normal completion path — the single-sided bound holds
        because this handler no-ops once nothing is left in flight, so the
        expiry render path never runs on a wave the bound did not catch.

        The wave itself is untouched: no cancel, no re-issue, no
        watchdog/pacing/request-shape change — it continues under the
        unchanged D53 lifecycle (indicator still live) and finalizes
        exactly as today. Never a current-cache claim while spans are
        missing: the residual wording below mirrors ``_finalize_history_wave``
        through the same ``_is_cache_current`` gate.
        """
        if self._closing:
            return  # D28.5: teardown never touches cleared widgets.
        if self._backfill_wave_start is None:
            return  # disarmed — a terminal path already ran; dead wave.
        session = self._session_for_facade()
        if session is None:
            return
        if not session._history_req_ids and not session._wave_plan_queue:
            return  # completed at/before the bound — normal path owns it.
        # P15-W3 (S-P15-3): missed target with spans still missing. The
        # wave is incomplete by construction here (tracked reqIds or queued
        # plans remain), and _is_cache_current is False whenever a wave is
        # in flight — so the surfacing routes through the unchanged gate
        # and no current-cache claim can accompany the marker (never a
        # string match). Latch the miss and refresh the existing D53
        # indicator at once: it reads "Backfill (partial): ..." from this
        # instant, and every post-expiry refresh keeps the marker until
        # the wave terminates through the unchanged clear path.
        self._backfill_expiry_missed = True
        self._refresh_backfill_indicator(session)
        # Persist/re-read/render head reused from _finalize_history_wave,
        # minus every terminal effect: no watchdog disarm, no baseline
        # clear, no indicator clear, no _pending_bars drain — the wave stays
        # live. Saves are idempotent (INSERT OR REPLACE), so the later
        # per-chunk and final saves change no row.
        mode = session._wave_extended_hours
        remaining = [
            b for bars in session._req_bars.values() for b in bars
        ]
        if remaining:
            BarCache.save_bars(remaining, ext_hours=mode)
        timeframe = session._wave_timeframe or self._current_tf
        all_bars = BarCache.get_bars(session.symbol, timeframe, ext_hours=mode)
        session.set_bars(timeframe, all_bars)
        # D27.1: same never-move-backward live-candle rule as the finalise —
        # re-apply the aggregator's forming bar so it survives the refresh.
        # Primary-chart only: background sessions have no live forming bar.
        if session is self._primary_session:
            agg = session.aggregator_for(timeframe)
            forming = agg.current_bar() if agg is not None else None
            if forming is not None:
                if all_bars:
                    self.chart_panel.update_last_bar(forming, False)
                else:
                    self.chart_panel.update_chart([forming])
        if not session._rt_seen:
            session.last_chart_price = (
                all_bars[-1].close if all_bars else None
            )
        # Verbatim AC-D16.4 shortfall for the missing remainder (same shape
        # as _finalize_history_wave; a stranded cause cannot be set here —
        # stranding finalizes immediately — so there is no cause suffix).
        missing_days = self._missing_backfill_trading_days(session, all_bars)
        failed_count = len(session._backfill_failed_req_ids)
        if missing_days:
            preview = ", ".join(d.isoformat() for d in missing_days[:5])
            self.status_bar.showMessage(
                f"{session.symbol} — backfill incomplete: "
                f"{len(missing_days)} trading day(s) still missing ({preview}).",
                10000,
            )
            _LOG.warning(
                "Historical backfill shortfall for %s [%s]: %s",
                session.symbol,
                timeframe,
                [d.isoformat() for d in missing_days],
            )
        elif failed_count:
            self.status_bar.showMessage(
                f"{session.symbol} — {failed_count} historical request(s) "
                "failed; chart may be incomplete.",
                10000,
            )
            _LOG.warning(
                "Historical backfill failed requests for %s [%s]: %s",
                session.symbol,
                timeframe,
                sorted(session._backfill_failed_req_ids),
            )
        else:
            # Same residual as _finalize_history_wave: a planner hole below
            # day presence, or a wave racing finalization — report the same
            # shortfall shape, never a freshness claim.
            if self._is_cache_current(session.symbol, timeframe, mode):
                self.status_bar.showMessage(
                    f"{session.symbol} — {len(all_bars)} bars. "
                    "Backfill still in flight.",
                    10000,
                )
            else:
                spans = find_missing_spans(
                    [b.ts for b in all_bars],
                    self._now_ts(),
                    timeframe,
                    ext_hours=mode,
                    min_sessions=settings.MIN_INTRADAY_SESSIONS,
                    is_futures=is_futures_root(session.symbol),
                )
                days = sorted(
                    {
                        day
                        for span in spans
                        for day in (
                            futures_trading_days(span.start_ts, span.end_ts)
                            if is_futures_root(session.symbol)
                            else trading_days(span.start_ts, span.end_ts)
                        )
                    }
                )
                if days:
                    preview = ", ".join(d.isoformat() for d in days[:5])
                    self.status_bar.showMessage(
                        f"{session.symbol} — backfill incomplete: "
                        f"{len(days)} trading day(s) still missing ({preview}).",
                        10000,
                    )
                    _LOG.warning(
                        "Historical backfill shortfall for %s [%s]: %s",
                        session.symbol,
                        timeframe,
                        [d.isoformat() for d in days],
                    )
                else:
                    self.status_bar.showMessage(
                        f"{session.symbol} — {len(all_bars)} bars. "
                        "Backfill still in flight.",
                        10000,
                    )

    def _is_cache_current(
        self, symbol: str, timeframe: str, extended_hours: bool
    ) -> bool:
        """D53.3 (S-P14-3): the single freshness gate for currency claims.

        True only when the planner reports zero missing spans for the
        current (symbol, timeframe, mode) triple AND no wave is in flight
        for the symbol's session (no tracked reqIds, no queued plans).
        Both call sites (the no-plans branch and the finalize path)
        consult this predicate — never a string match — so the whole
        claim family ("Cache current" and equivalents) is gated, never
        one literal. The stranded-with-missing-days end state keeps the
        verbatim AC-D16.4 shortfall instead.
        """
        session = self._sessions.get(symbol.upper())
        if session is not None:
            if session._history_req_ids or session._wave_plan_queue:
                return False
        cached_ts = [
            b.ts
            for b in BarCache.get_bars(
                symbol, timeframe, ext_hours=extended_hours
            )
        ]
        missing = find_missing_spans(
            cached_ts,
            self._now_ts(),
            timeframe,
            ext_hours=extended_hours,
            min_sessions=settings.MIN_INTRADAY_SESSIONS,
            is_futures=is_futures_root(symbol),
        )
        return not missing

    # ── Drawing slots ─────────────────────────────────────────────────────────

    def _refresh_drawing_groups(self, symbol: str):
        groups = DrawingStore.groups_for_symbol(symbol)
        # P9 (S-P9-2 / finding 3.4): re-validate the active ID on every
        # reload. A group deleted since selection (or a stale foreign ID)
        # clears to None so the combo falls back to Ungrouped and the tool
        # state is re-pushed below. The ticker-change clear in load_chart is
        # preserved as-is (it runs before this; already-None is a no-op here).
        if (
            self._active_draw_group_id is not None
            and self._active_draw_group_id not in {g.id for g in groups}
        ):
            self._active_draw_group_id = None
        self.draw_set_combo.blockSignals(True)
        self.draw_set_combo.clear()
        self.draw_set_combo.addItem("— Ungrouped —", None)
        for group in groups:
            self.draw_set_combo.addItem(group.name, group.id)
        index = self.draw_set_combo.findData(self._active_draw_group_id)
        self.draw_set_combo.setCurrentIndex(index if index >= 0 else 0)
        self.draw_set_combo.blockSignals(False)
        self._apply_active_draw_group()

    def _apply_active_draw_group(self):
        color = DEFAULT_DRAWING_COLOR
        groups = DrawingStore.groups_for_symbol(self._current_symbol) if self._current_symbol else []
        for group in groups:
            if group.id == self._active_draw_group_id and group.color:
                color = group.color
        drawing_actions = self._drawing_actions()
        if drawing_actions is not None:
            drawing_actions.set_active_group(self._active_draw_group_id, color)

    def _on_active_draw_group_changed(self, _index: int):
        self._active_draw_group_id = self.draw_set_combo.currentData()
        self._apply_active_draw_group()

    def _on_draw_tool_changed(self, label: str):
        tool = {
            "Cursor": "cursor",
            "Trendline": "trendline",
            "Horizontal": "horizontal",
            "Zone": "zone",
            "Fibonacci": "fibonacci",
            "Measure": "measure",
        }.get(label, "cursor")
        if tool != "cursor" and self.alarm_mode_btn.isChecked():
            self.alarm_mode_btn.setChecked(False)
        self._chart_call("set_drawing_tool", tool)

    def _reset_draw_combo_to_cursor(self):
        """Show "Cursor" in the drawing combo without re-arming the tool (ESC-017).

        The router clears the drawing overlay tool when the magnifier is invoked
        mid-draw (TR-4) or when the symbol changes (TR-17). The combo must follow,
        or the stale label swallows the next ``currentTextChanged`` and the same
        tool can never be re-armed. ``blockSignals`` keeps this programmatic reset
        from looping back into ``_on_draw_tool_changed`` mid-transition.
        """
        combo = getattr(self, "draw_combo", None)
        if combo is None or combo.currentText() == "Cursor":
            return
        combo.blockSignals(True)
        try:
            combo.setCurrentText("Cursor")
        finally:
            combo.blockSignals(False)

    def _on_drawing_tool_mode_changed(self, tool: str):
        """Mirror the overlay's active tool: fall back to Cursor when it clears."""
        if tool == "cursor":
            self._reset_draw_combo_to_cursor()

    def _on_drawing_created(self, drawing):
        # D28.2: the main chart is the sole writer of drawings; the session
        # fans the new state out to all attached views (3c pop-outs read-only).
        # P9 (S-P9-1 / finding 3.1): the page stamps the toolbar's active
        # group, but a read-only view may submit a stale ID from another
        # symbol — coerce a foreign group to None (ungrouped) so a commit can
        # never write across symbols, and never crash on it (AR-P9-1).
        if getattr(drawing, "group_id", None) is not None:
            valid_ids = {g.id for g in DrawingStore.groups_for_symbol(
                getattr(drawing, "symbol", "") or "")}
            if drawing.group_id not in valid_ids:
                drawing.group_id = None
        drawing_id = DrawingStore.create_drawing(drawing)
        drawing.id = drawing_id
        session = self._session_for_facade()
        if session is not None:
            session.reload_drawings()
            session.sync_drawings_to_views()
        self.status_bar.showMessage(
            f"Drawing added ({drawing.kind}) on {drawing.symbol}.", 3000
        )

    def _on_drawing_updated(self, drawing_id: int, payload: dict, color: str):
        # D27.10: persist the edited colour alongside the payload so a reload
        # shows the edited colour (AC-D27.10).
        DrawingStore.update_drawing(drawing_id, payload, color=color)
        session = self._session_for_facade()
        if session is not None:
            session.reload_drawings()
            session.sync_drawings_to_views()

    def _drawing_group_locked(self, drawing_id: int) -> bool:
        """Whether the drawing's group is locked — the delete-path lock read.

        S-P10-4: ``DrawingGroup.locked`` is the source of truth, read here at
        the operation surface (never cached on the drawing row). Un grouped
        drawings and unknown ids are unlocked; a lookup failure fails open
        so a transient store hiccup cannot wedge the delete path. Color and
        style edits intentionally bypass this guard (Q69).
        """
        try:
            cursor = db.conn.cursor()
            cursor.execute(
                "SELECT group_id FROM drawings WHERE id=?", (int(drawing_id),)
            )
            row = cursor.fetchone()
            if row is None or row[0] is None:
                return False
            cursor.execute(
                "SELECT locked FROM drawing_groups WHERE id=?", (row[0],)
            )
            group = cursor.fetchone()
        except Exception:
            _LOG.warning("lock lookup failed for drawing %r", drawing_id,
                         exc_info=True)
            return False
        return bool(group is not None and group[0])

    def _on_drawing_deleted(self, drawing_id: int):
        # S-P10-4: a locked drawing refuses the delete — the store row and
        # the rendered geometry stay intact (no delete, no reload, no
        # fan-out). Color/style edits bypass this guard.
        if self._drawing_group_locked(drawing_id):
            self.status_bar.showMessage(
                "Drawing is locked — unlock its set to delete.", 2000
            )
            return
        DrawingStore.delete_drawing(drawing_id)
        session = self._session_for_facade()
        if session is not None:
            session.reload_drawings()
            session.sync_drawings_to_views()
        self.status_bar.showMessage("Drawing deleted.", 2000)

    def _on_drawing_selection_changed(self, drawing_id: int):
        self.draw_delete_btn.setEnabled(drawing_id >= 0)

    def _delete_selected_drawing(self):
        drawing_actions = self._drawing_actions()
        delete = getattr(drawing_actions, "delete_selected", None)
        if callable(delete):
            delete()
            return
        # LWC surface (no imperative delete_selected): route the toolbar Del
        # button through the guarded delete path (S-P10-4). A locked
        # selection is refused with the row and geometry intact; nothing
        # selected is a no-op.
        selected_id = getattr(self.chart_panel, "selected_drawing", None)
        if selected_id is None:
            return
        self._on_drawing_deleted(int(selected_id))

    def _open_drawing_groups_dialog(self):
        if not self._current_symbol:
            self.status_bar.showMessage("Load a symbol before managing drawing sets.", 3000)
            return
        dialog = DrawingGroupsDialog(self._current_symbol, self)
        dialog.changed.connect(self._on_drawing_groups_changed)
        dialog.exec()

    def _on_drawing_groups_changed(self):
        if not self._current_symbol:
            return
        session = self._session_for_facade()
        if session is not None:
            session.reload_drawings()
            session.sync_drawings_to_views()
        self._refresh_drawing_groups(self._current_symbol)

    # ── Historical data slots ─────────────────────────────────────────────────

    def _on_historical_bar(self, reqId: int, bar):
        if self._closing:
            return  # D28.5: teardown never touches cleared widgets.
        # D28.2: route by reqId → session (priming vs wave handled inside).
        session = self._session_for_req_id(reqId)
        if session is None:
            return
        session.on_historical_bar(reqId, bar)
        # P14-W1 (S-P14-1): wave progress refreshes the permanent indicator.
        self._refresh_backfill_indicator(session)

    def _on_historical_data_end(self, reqId: int):
        if self._closing:
            return  # D28.5
        # D28.2: route by reqId → session.
        session = self._session_for_req_id(reqId)
        if session is None:
            return
        session.on_historical_data_end(reqId)
        # P14-W1 (S-P14-1): per-chunk completion refreshes the indicator; the
        # last chunk finalises through _on_session_wave_complete below.
        self._refresh_backfill_indicator(session)

    # ── D37 S0 routing ───────────────────────────────────────────────

    def _on_session_wave_complete(self, session: TickerSession) -> None:
        """A session's backfill wave emptied — finalize (persist + render)."""
        # In 3b only the primary session backfills; a non-primary completion
        # still persists (its data is real) but doesn't drive the chart.
        self._finalize_history_wave(session)
        # P19-T2 (S-P19-4): consume the pending-prefetch marker with a
        # fresh-viewport re-evaluation. Finalize runs first so the indicator
        # and elapsed baseline are terminally cleared before any chained wave
        # raises them afresh; without a marker this is a no-op.
        if session._pending_prefetch:
            session._pending_prefetch = False
            self._consume_pending_prefetch(session)

    def _on_session_prime_complete(self, session: TickerSession) -> None:
        """A session's priming finished (or failed open) — attach live feed."""
        # S-P20-3: a 200-rejected contract never fails open to the live feed.
        if session._contract_rejected_200:
            return
        if session.symbol == self._current_symbol:
            self._attach_live_feed_if_current(session)

    def _on_session_prime_timeout(self, session: TickerSession) -> None:
        # Backstop: priming never answered — fail open to the live feed.
        # P33/D128 (S-P33-8): retire the request first — routing entry
        # unregistered and exactly one capability-guarded cancel issued
        # before the id is cleared.
        session._retire_prime_request()
        session._prime_timer.stop()
        self._on_session_prime_complete(session)

    def _finalize_history_wave(self, session: TickerSession | None = None) -> None:
        """Persist, re-read and render once the last backfill request ends.

        If the wave was *stranded* (watchdog timeout or transport disconnect),
        ``_finalize_stranded_history_wave`` has set the session's
        ``_history_stranded_reason``. That cause is purely diagnostic: it
        fabricates no bar and changes no behaviour — it is appended to the
        AC-D16.4 shortfall line and the WARNING record so a timeout and a
        disconnect are distinguishable. For a normal (non-stranded) finalise
        the reason is empty and the wording is unchanged.

        P7-W1 (S-P7-2): completed chunks are already ``save_bars``-persisted
        per chunk by ``TickerSession.on_historical_data_end`` — this final
        save covers only never-completed members' partial bars (failed
        members dropped by ``on_historical_error``), so a full wave still
        costs exactly one save per completed chunk.

        The session defaults to the current symbol's session (test seam).
        """
        if session is None:
            session = self._session_for_facade()
            if session is None:
                return
        session._disarm_history_wave_watchdog()
        # P26/D72/D76: a finalised wave can never be parked and its readiness
        # episode dies with it — no terminal path leaves a stale park behind.
        session._wave_parked = False
        session._wave_deferral_reason = ""
        session._wave_not_ready_announced = False
        # P14-W2 (S-P14-2): the wave terminated (normal or stranded) — clear
        # the session elapsed baseline so the next wave re-stamps it.
        # (Cancel paths clear it via _cancel_history_requests; the finalize
        # funnel covers the normal-completion path, which never cancels.)
        session._wave_start_ts = None
        new_count = len(session._pending_bars)
        # D42/S18+S19: the wave's mode scopes the save/get/prune, and the
        # retention keep is the floor-aware budget so the fetched depth floor
        # survives retention (a flat RETENTION_BARS would prune it away).
        # P7-W1 (S-P7-2): completed chunks are already persisted per chunk;
        # only never-completed members' partial bars remain in _req_bars.
        mode = session._wave_extended_hours
        remaining = [
            b for bars in session._req_bars.values() for b in bars
        ]
        if remaining:
            BarCache.save_bars(remaining, ext_hours=mode)
        timeframe = session._wave_timeframe or self._current_tf
        # D28.4: keep the on-disk cache bounded per (symbol, timeframe, mode).
        BarCache.prune(
            session.symbol, timeframe,
            ext_hours=mode,
            keep=floor_bar_budget(timeframe, mode),
        )
        all_bars = BarCache.get_bars(session.symbol, timeframe, ext_hours=mode)
        # D28.2: session-owned bars; the emit drives the view render.
        session.set_bars(timeframe, all_bars)
        # D27.1: _last_chart_price must never move backward. If realtime bars
        # were observed since load, the live price is newer than the historical
        # close — rewinding would fabricate a discontinuous (prev, curr) pair
        # and phantom-fire alarms. Skip the assignment in that case.
        if not session._rt_seen:
            session.last_chart_price = (
                all_bars[-1].close if all_bars else None
            )
        # D27.1 (second clause): update_chart is a full refresh that wipes the
        # live forming candle appended by update_last_bar. Re-apply the
        # aggregator's forming bar so the live candle survives finalize.
        # Primary-chart only: background sessions have no live forming bar
        # on the main chart.
        if session is self._primary_session:
            agg = session.aggregator_for(timeframe)
            forming = agg.current_bar() if agg is not None else None
            if forming is not None:
                if all_bars:
                    self.chart_panel.update_last_bar(forming, False)
                else:
                    # No history at all: the forming bar is the only bar.
                    self.chart_panel.update_chart([forming])
        session._pending_bars = []

        # Read and clear the stranded-wave cause (diagnostic suffix only).
        reason = session._history_stranded_reason
        session._history_stranded_reason = ""
        cause = f" [{reason}]" if reason else ""

        missing_days = self._missing_backfill_trading_days(session, all_bars)
        failed_count = len(session._backfill_failed_req_ids)
        if missing_days:
            preview = ", ".join(d.isoformat() for d in missing_days[:5])
            self.status_bar.showMessage(
                f"{session.symbol} — backfill incomplete: "
                f"{len(missing_days)} trading day(s) still missing ({preview})."
                f"{cause}",
                10000,
            )
            _LOG.warning(
                "Historical backfill shortfall for %s [%s]: %s%s",
                session.symbol,
                timeframe,
                [d.isoformat() for d in missing_days],
                cause,
            )
        elif failed_count:
            self.status_bar.showMessage(
                f"{session.symbol} — {failed_count} historical request(s) "
                f"failed; chart may be incomplete.{cause}",
                10000,
            )
            _LOG.warning(
                "Historical backfill failed requests for %s [%s]: %s%s",
                session.symbol,
                timeframe,
                sorted(session._backfill_failed_req_ids),
                cause,
            )
        else:
            # D53.3 (S-P14-3): the completion line must never read as a
            # current-cache claim while the planner still reports missing
            # spans or a wave is in flight — consult the single predicate.
            # A stranded-with-missing-days wave keeps the verbatim AC-D16.4
            # shortfall above; this branch only handles the residual
            # disagreement (a planner hole below day presence, or a wave
            # racing finalization) with the same shortfall shape — never a
            # fresh claim.
            if self._is_cache_current(session.symbol, timeframe, mode):
                # D27.4: never declare "live" unconditionally — report the
                # actual stream-health state (usually "awaiting first bar" here;
                # the badge flips to live when the first bar arrives).
                stream_note = session.stream_health.describe()
                self.status_bar.showMessage(
                    f"{session.symbol} — {len(all_bars)} bars "
                    f"({new_count} new). Stream {stream_note}{cause}."
                )
            else:
                spans = find_missing_spans(
                    [b.ts for b in all_bars],
                    self._now_ts(),
                    timeframe,
                    ext_hours=mode,
                    min_sessions=settings.MIN_INTRADAY_SESSIONS,
                    is_futures=is_futures_root(session.symbol),
                )
                days = sorted(
                    {
                        day
                        for span in spans
                        for day in (
                            futures_trading_days(span.start_ts, span.end_ts)
                            if is_futures_root(session.symbol)
                            else trading_days(span.start_ts, span.end_ts)
                        )
                    }
                )
                if days:
                    preview = ", ".join(d.isoformat() for d in days[:5])
                    self.status_bar.showMessage(
                        f"{session.symbol} — backfill incomplete: "
                        f"{len(days)} trading day(s) still missing ({preview})."
                        f"{cause}",
                        10000,
                    )
                    _LOG.warning(
                        "Historical backfill shortfall for %s [%s]: %s%s",
                        session.symbol,
                        timeframe,
                        [d.isoformat() for d in days],
                        cause,
                    )
                else:
                    # Planner-clean but a wave still in flight: report the
                    # counts with no freshness claim at all.
                    self.status_bar.showMessage(
                        f"{session.symbol} — {len(all_bars)} bars "
                        f"({new_count} new). Finalized while a wave is in "
                        f"flight{cause}."
                    )
        # P14-W1: the wave terminated (normal or stranded) — the indicator
        # returns to idle. (Stranded/disconnect paths funnel through here.)
        self.clear_backfill_indicator()

    def _missing_backfill_trading_days(
        self, session: TickerSession, bars
    ) -> list:
        """Trading days the completed wave left empty (no bar fabricated).

        D42 / AC-D16.9: presence is the SAME exported mode-aware predicate the
        planner uses (``services.backfill_service.present_days``) — a day whose
        cached bars all lie outside the current mode's session window (a
        present-but-mode-empty day) is reported as missing, so the planner and
        the AC-D16.4 shortfall report cannot disagree about presence.
        S-P20-5: futures roots use calendar-day presence (Saturday the only
        closure) and futures day enumeration, matching the planner's
        ``is_futures`` consult.
        """
        if not session._backfill_missing_spans:
            return []
        mode = session._wave_extended_hours
        is_fut = is_futures_root(session.symbol)
        present = present_days((b.ts for b in bars), mode, is_futures=is_fut)
        enumerate_days = (
            futures_trading_days if is_fut else trading_days
        )
        missing = []
        for span in session._backfill_missing_spans:
            for day in enumerate_days(span.start_ts, span.end_ts):
                if day not in present:
                    missing.append(day)
        return missing

    # ── Real-time bar slot ────────────────────────────────────────────────────

    def _on_realtime_bar(self, reqId: int, time: int, o: float, h: float,
                         l: float, c: float, vol: float, wap: float, count: int):
        if self._closing:
            return  # D28.5: teardown never touches cleared widgets.
        # D28.2: route by reqId → TickerSession. Unknown reqIds (stale,
        # pre-extraction, or foreign) are ignored.
        session = self._session_for_req_id(reqId)
        if session is None:
            return
        was_live = session.stream_health.is_live
        session.on_realtime_bar(reqId, time, o, h, l, c, vol)
        if not was_live and session.stream_health.is_live:
            # D27.4: first bar on the subscription -> the stream is live.
            self._rt_retry_timer.stop()
            self._update_stream_badge()

    def _on_session_tick_price(self, req_id: int, tick_type: int,
                               price: float) -> None:
        """A trade print for a session's tick line (D105/D108).

        Only LAST advances a candle (A254); the watchlist keeps its own slot
        (Qt fans out to both) and nothing here reads size or depth. Routing is
        by the tick-only reqId map, never ``_req_to_session``.
        """
        if tick_type != _LAST_TRADE_TICK_TYPE:
            return
        session = self._tick_req_to_session.get(req_id)
        if session is not None:
            session.on_tick_price(req_id, price)

    def _on_aggregated_bar(self, bar: Bar, is_new_candle: bool):
        """Legacy entry point: route into the current symbol's session.

        Production flow goes aggregator -> session._on_aggregated_bar
        directly; this router exists for tests driving the window.
        """
        self.get_or_create_session(self._current_symbol)._on_aggregated_bar(
            bar, is_new_candle
        )

    def _on_session_alarm_triggered(self, symbol: str, triggered: list) -> None:
        """Toast + sound exactly once per trigger event (A57).

        The badge reflects the main-chart symbol only (FR-4.3); a trigger
        for a background symbol still toasts + sounds.
        """
        lines = [self._alarm_toast_line(a) for a in triggered]
        self.toast.show_message(f"Alarm: {symbol} @ " + ", ".join(lines))
        if any(a.sound for a in triggered):
            self.sound_service.play_alarm()
        if symbol == self._current_symbol:
            self._refresh_alarm_badge()

    @staticmethod
    def _alarm_toast_line(alarm) -> str:
        """D39: burst alarms toast with their tape attribution and z-score."""
        if getattr(alarm, "kind", "price") == "volume_burst":
            text = "Volume burst"
            proxy_label = (alarm.params or {}).get("proxy_label")
            if proxy_label:
                text += f" on {proxy_label}"
            z = getattr(alarm, "trigger_z", None)
            if z is not None:
                text += f" (z={z:.1f})"
            if alarm.note:
                text += f" ({alarm.note})"
            return text
        if alarm.note:
            return f"{alarm.price:.4f} ({alarm.note})"
        return f"{alarm.price:.4f}"

    # ── Chart controls ────────────────────────────────────────────────────────

    def _on_mode_changed(self, label: str):
        mode_by_label = {
            "Candles": ChartMode.CANDLES,
            "Hollow": ChartMode.HOLLOW,
            "Heikin-Ashi": ChartMode.HEIKIN,
            "Line": ChartMode.LINE,
            "Area": ChartMode.AREA,
        }
        mode = mode_by_label.get(label, ChartMode.CANDLES)
        # The LWC engine names modes with the shared lower-case strings; the
        # ChartMode enum stays the single mode vocabulary.
        self._chart_call("set_mode", getattr(mode, "value", str(mode)))

    def _open_studies_dialog(self):
        dialog = StudiesDialog(self._current_studies, self)
        dialog.studies_changed.connect(self._on_studies_changed)
        # D21.7 / VIS-D21.2: keep the invoking button visibly active while its
        # modal popup is open, and clear the highlight when it closes.
        set_button_active(self.studies_btn, True)
        try:
            dialog.exec()
        finally:
            set_button_active(self.studies_btn, False)

    def _open_alarm_dialog(self):
        if not self._current_symbol:
            self.status_bar.showMessage("Load a symbol before creating alarms.", 3000)
            return
        dialog = AlarmDialog(self._current_symbol, self._last_chart_price, self)
        dialog.alarms_changed.connect(self._reload_current_alarms)
        # D21.7 / VIS-D21.2: highlight the invoking button while the modal popup
        # is open; clear it (even on an exception) once the dialog closes.
        set_button_active(self.alarms_btn, True)
        try:
            dialog.exec()
        finally:
            set_button_active(self.alarms_btn, False)
        self._reload_current_alarms()

    def _on_studies_changed(self, studies: list[dict]):
        # D28.2: the main chart is the sole writer of studies; the session
        # fans the new config out to all attached views (3c pop-outs).
        session = self._session_for_facade()
        if session is not None:
            session.set_studies(studies)
        if self._current_symbol:
            StudyStore.save(self._current_symbol, deepcopy(studies))
            self.status_bar.showMessage(
                f"{self._current_symbol} studies saved.", 3000
            )

    def _load_studies_for_symbol(self, symbol: str) -> list[dict]:
        saved_by_type = {study["type"]: study for study in StudyStore.load(symbol)}
        merged: list[dict] = []
        for default in DEFAULT_STUDIES:
            cfg = deepcopy(default)
            saved = saved_by_type.get(cfg["type"])
            if saved:
                cfg["enabled"] = saved.get("enabled", cfg["enabled"])
                cfg["params"].update(saved.get("params", {}))
            merged.append(cfg)
        return merged

    def _reload_current_alarms(self):
        if not self._current_symbol:
            return
        self._current_alarms = AlarmStore.load(self._current_symbol)
        self._refresh_alarm_badge()
        # D25: alarm CRUD → reconcile headless monitors.
        self.alarm_monitor.on_alarm_changed()

    def _refresh_alarm_badge(self):
        active_count = sum(
            1 for alarm in self._current_alarms
            if alarm.active and not alarm.triggered
        )
        triggered_count = sum(1 for alarm in self._current_alarms if alarm.triggered)
        label = f"Alarms ({active_count})"
        if triggered_count:
            label += f" / {triggered_count}"
        self.alarms_btn.setText(label)
        self.chart_panel.set_alarms(self._current_alarms)

    # ── Alarm overlay slots ───────────────────────────────────────────────────

    def _on_alarm_mode_toggled(self, enabled: bool):
        self.chart_panel.set_alarm_mode(enabled)
        if enabled:
            # ESC-017: same signal-blocked reset the router-driven path uses.
            self._reset_draw_combo_to_cursor()
            # D21.8 / AC-D21.8.2: no timeout — the hint stays visible for as long
            # as Alarm Mode is armed (not the previous 4000 ms).
            self.status_bar.showMessage(ALARM_MODE_STATUS_MESSAGE)
        else:
            # D21.8 / AC-D21.8.2: clear the persistent hint when the mode ends.
            # Every exit path (button toggled off, an alarm placed, a drawing
            # tool selected, the mode otherwise exited) funnels through this
            # signal, so the hint cannot outlive the mode and mask later messages.
            self._clear_alarm_mode_status()

    def _clear_alarm_mode_status(self):
        """Remove the persistent Alarm-Mode hint if it is still on screen.

        Guarded on the current message so an unrelated, later status message is
        never wiped when Alarm Mode ends (AC-D21.8.2: the hint must not
        permanently mask later messages).
        """
        if self.status_bar.currentMessage() == ALARM_MODE_STATUS_MESSAGE:
            self.status_bar.clearMessage()

    def _on_sound_toggled(self, enabled: bool):
        self.sound_service.set_enabled(enabled)

    # ── D17 Phase 2: live dock-width clamp + Watchlist width slots ───────────

    def _read_persisted_width(self) -> int:
        """The raw persisted watchlist width (default ~220, never <150).

        Kept separately from the provisional clamped value so the deferred
        post-``show()`` setup can re-apply the *user's request* against the real
        chart area rather than merely re-clamping the provisional width.
        """
        try:
            raw = self._settings.value(WATCHLIST_WIDTH_KEY)
            width = int(raw) if raw is not None else DEFAULT_WATCHLIST_WIDTH
        except (TypeError, ValueError) as exc:
            # Q-43: corrupt persisted width — logged, falls back to default.
            _LOG.debug("Persisted watchlist width unreadable (%r): %s", raw, exc)
            width = DEFAULT_WATCHLIST_WIDTH
        return max(WATCHLIST_MIN_WIDTH, width)

    def _chart_area_width(self) -> int:
        """The chart-area width: ``centralWidget().width()`` (B1).

        Falls back to the window width when the central widget is absent or not
        yet laid out (e.g. during ``__init__``, before ``show()``), so the
        helpers never see a zero denominator.
        """
        central = self.centralWidget()
        width = central.width() if central is not None else 0
        if width <= 0:
            width = self.width()
        return int(width)

    def _right_dock_available(self) -> bool:
        """True when the single right region exists and is visible on screen.

        When it is hidden/detached (D17's tests hide the right docks) the shared
        clamp must fall back to the watchlist-only rule so a phantom right region
        does not reserve chart-area budget it is not using.
        """
        dock = getattr(self, "right_dock", None)
        if dock is None:
            return False
        try:
            return bool(dock.isVisible())
        except Exception as exc:
            # Q-43: layout probe best-effort — logged, treated as hidden.
            _LOG.debug("right_dock visibility probe failed: %s: %s",
                       type(exc).__name__, exc)
            return False

    def _compute_right_dock_collapsed_min_width(self) -> int:
        """D21.13: minimum width of the region once the panel is collapsed.

        The collapsed region is a vertical strip holding the Option Spreads
        header button, so its width is that button's
        ``sizeHint`` plus the standard margins, floored at
        :data:`RIGHT_DOCK_COLLAPSED_MIN_WIDTH`. Never raises.
        """
        try:
            button = getattr(self.option_spreads_panel, "header_button", None)
            content = button.sizeHint().width() if button is not None else 0
            return max(
                RIGHT_DOCK_COLLAPSED_MIN_WIDTH,
                int(content) + 2 * RIGHT_DOCK_COLLAPSED_MARGIN,
            )
        except Exception as exc:
            # Q-43: layout probe best-effort — logged, floor value kept.
            _LOG.debug("Collapsed min-width probe failed: %s: %s",
                       type(exc).__name__, exc)
            return RIGHT_DOCK_COLLAPSED_MIN_WIDTH

    def _right_region_is_collapsed(self) -> bool:
        """True when the right-region panel is collapsed to its button."""
        try:
            return bool(self.option_spreads_panel.is_collapsed())
        except Exception as exc:
            # Q-43: layout probe best-effort — logged, treated as expanded.
            _LOG.debug("Right-region collapse probe failed: %s: %s",
                       type(exc).__name__, exc)
            return False

    def _on_right_panel_toggled(self, _checked: bool = False) -> None:
        """Re-layout the right region after a per-panel hide/show toggle (D21.13)."""
        try:
            self._sync_right_dock_collapse()
        except Exception as exc:
            # Q-43: layout best-effort — logged, toggle state already applied.
            _LOG.debug("Right-dock collapse sync failed: %s: %s",
                       type(exc).__name__, exc)

    def _sync_right_dock_collapse(self) -> None:
        """Apply the D21.13 right-region collapse state.

        * hidden: relax the dock's (and the panel's) minimum width to the button
          strip and pin the dock to it explicitly via
          ``_resize_docks_guarded`` so the chart reclaims the width
          (AC-D21.13.3);
        * otherwise: restore ``RIGHT_DOCK_MIN_WIDTH`` and re-run the B3
          cross-clamp.
        """
        collapsed = self._right_region_is_collapsed()
        self._right_region_collapsed = collapsed

        right_dock = getattr(self, "right_dock", None)
        widgets = (
            right_dock,
            getattr(self, "option_spreads_panel", None),
        )
        if collapsed:
            collapsed_w = self._right_dock_collapsed_min_width
            for widget in widgets:
                if widget is not None:
                    widget.setMinimumWidth(collapsed_w)
            if right_dock is not None:
                self._resize_docks_guarded([right_dock], [collapsed_w])
        else:
            for widget in widgets:
                if widget is not None:
                    widget.setMinimumWidth(RIGHT_DOCK_MIN_WIDTH)
            self._apply_dock_widths()
        # The dock's layout minimum is recomputed on the next layout pass, so the
        # immediate resize above can be clamped back to the pre-collapse minimum.
        # Re-apply on the next event-loop turn (when the new minimum has settled)
        # so the collapsed width actually sticks.
        try:
            QTimer.singleShot(0, self._apply_dock_widths)
        except Exception as exc:
            # Q-43: deferred-apply best-effort — logged.
            _LOG.debug("Right-dock deferred apply scheduling failed: %s: %s",
                       type(exc).__name__, exc)

    def _plan_dock_widths(self, chart_area: int, requested_left, requested_right,
                          left_collapsed: bool = False):
        """Resolve ``(left, right)`` for the chart area, never below a dock minimum.

        ``left_collapsed`` (D44) is forwarded verbatim to the pure helper: when
        the watchlist body is collapsed the left dock is fixed at
        :data:`ui.dock_layout.WATCHLIST_COLLAPSED_WIDTH` and the 150px expanded
        minimum does not apply. The default ``False`` keeps the expanded call
        bit-for-bit unchanged.

        Delegates to the pure :func:`ui.dock_layout.plan_dock_widths` (B3
        cross-clamp, single source of truth). The pure helper owns *all* of the
        clamp logic — per-dock caps, the combined chart-minimum cross-clamp, and
        the hard guarantee that neither width drops below its dock minimum (its
        shrink loop was corrected under T52/ESC-026). This method adds no repair
        of its own: the D18 guarantees rest solely on the helper.

        Because the cap denominator is the **post-resize** chart area
        (``centralWidget().width()`` changes as the docks resize), a single pass
        would leave the dock over ``floor(0.40 × chart_area_after)`` — the
        accepted reading of AC-D18.2 is the chart area *after* the resize. The
        plan is therefore iterated to a fixed point: each pass plans against the
        chart area that the previous pass would produce, using the invariant
        ``S = chart_area + current_left + current_right`` (the region housing the
        chart and both docks). The cap contraction (0.4 / 0.5 < 1) makes this
        converge, so the returned width is self-consistent with the chart area it
        leaves behind.
        """
        try:
            cur_left = self.watchlist_dock.width()
            cur_right = self.right_dock.width()
        except Exception as exc:
            # Q-43: layout probe best-effort — logged, requested widths kept.
            _LOG.debug("Dock width probe failed: %s: %s",
                       type(exc).__name__, exc)
            cur_left = requested_left if requested_left is not None else 0
            cur_right = requested_right if requested_right is not None else 0
        invariant = chart_area + int(cur_left) + int(cur_right)

        ca = chart_area
        left, right = None, None
        previous = None
        for _ in range(24):
            left, right = plan_dock_widths(
                ca, int(requested_left), int(requested_right),
                left_collapsed=left_collapsed,
            )

            if (left, right) == previous:
                break
            previous = (left, right)
            next_ca = invariant - left - right
            if next_ca <= 0:
                break
            ca = next_ca
        return int(left), int(right)

    def _sync_watchlist_min_width(self, collapsed: bool) -> None:
        """D44: relax/restore the watchlist dock minimum for the collapse state.

        The panel carries ``WATCHLIST_MIN_WIDTH`` (150px) as its minimum, which
        would otherwise pin the dock at 150 and defeat the collapsed thin bar.
        Mirrors the D21.13 right-region pin (:meth:`_sync_right_dock_collapse`):
        the minimum is relaxed to
        :data:`ui.dock_layout.WATCHLIST_COLLAPSED_WIDTH` while collapsed and
        restored to ``WATCHLIST_MIN_WIDTH`` when expanded. Idempotent and never
        raises.
        """
        target = WATCHLIST_COLLAPSED_WIDTH if collapsed else WATCHLIST_MIN_WIDTH
        for widget in (
            getattr(self, "watchlist_dock", None),
            getattr(self, "watchlist_panel", None),
        ):
            if widget is None:
                continue
            try:
                if widget.minimumWidth() != target:
                    widget.setMinimumWidth(target)
            except Exception as exc:
                # Q-43: layout best-effort — logged per widget.
                _LOG.debug("Watchlist min-width relax/restore failed: %s: %s",
                           type(exc).__name__, exc)

    def _on_watchlist_collapsed_changed(self, collapsed: bool) -> None:
        """D44: the watchlist collapse transition (title-bar swap + width pin).

        Mirrors :meth:`_sync_right_dock_collapse`:

        * swap the dock's title-bar widget — the thin
          ``panel.collapsed_handle`` while collapsed, the header strip on
          expand (un-hidden as it is restored, so the title bar is never a
          hidden widget) — so the dock stays movable/floatable (A78);
        * relax/restore the minimum widths (panel + dock) via
          :meth:`_sync_watchlist_min_width`;
        * pin the dock to the collapsed width — or, on expand, back to the
          tracked expanded width ``self._watchlist_width`` (the width held
          immediately before collapsing, AC-D44.2) — then re-apply on the next
          event-loop turn, because the dock's layout minimum is only recomputed
          on the next layout pass, so the immediate resize can be clamped back
          to the pre-collapse minimum.

        Never raises.
        """
        try:
            dock = getattr(self, "watchlist_dock", None)
            panel = getattr(self, "watchlist_panel", None)
            if dock is None or panel is None:
                return
            collapsed = bool(collapsed)

            # 1. The title-bar-widget swap (A78).
            if collapsed:
                dock.setTitleBarWidget(panel.collapsed_handle)
            else:
                panel.header_bar.setVisible(True)
                dock.setTitleBarWidget(panel.header_bar)

            # 2. The minimum-width flip (panel + dock -> 30 / 150).
            self._sync_watchlist_min_width(collapsed)

            # 3. Pin the width now, then re-apply on the next event-loop turn.
            target = (
                WATCHLIST_COLLAPSED_WIDTH
                if collapsed
                else int(getattr(self, "_watchlist_width", WATCHLIST_MIN_WIDTH))
            )
            self._resize_docks_guarded([dock], [target])
            QTimer.singleShot(0, self._apply_dock_widths)
        except Exception as exc:
            # Q-43: collapse-transition best-effort — logged.
            _LOG.debug("Watchlist collapse transition failed: %s: %s",
                       type(exc).__name__, exc)

    def _mark_toolbar_user_scrolled(self, *_args) -> None:
        """Q-66: record that the user deliberately scrolled the toolbar.

        Connected to the horizontal scrollbar's ``sliderPressed`` /
        ``actionTriggered`` and set from the viewport wheel filter. Programmatic
        ``setValue`` calls emit neither signal, so startup normalization can
        never be mistaken for a user scroll.
        """
        self._toolbar_user_scrolled = True

    def _reset_toolbar_scroll_if_untouched(self) -> None:
        """Q-66: pin ``ToolbarScroll`` to its left edge until the user scrolls.

        The scroll area can scroll itself to keep a focused child visible
        during the early layout pass (the viewport is still tiny before the
        deferred dock restore) and nothing used to reset the offset, so the
        toolbar opened a few pixels in, hiding "Sy" of "Symbol:". Until a
        deliberate user scroll happens, every deferred/resize/clamp pass
        forces the horizontal value back to 0. A user scroll is never undone.
        """
        if getattr(self, "_toolbar_user_scrolled", True):
            return
        scroll = getattr(self, "toolbar_scroll", None)
        if scroll is None:
            return
        try:
            bar = scroll.horizontalScrollBar()
            if bar.value() != 0:
                bar.setValue(0)
        except Exception as exc:
            # Q-66: scroll normalization best-effort — logged.
            _LOG.debug("Toolbar scroll reset failed: %s: %s",
                       type(exc).__name__, exc)

    def _apply_dock_widths(self, requested_left: int | None = None,
                           requested_right: int | None = None) -> int:
        """Shared, idempotent dock-width clamp (D17 watchlist + D18 right region).

        Reads the current chart area (``centralWidget().width()``) and clamps both
        docks against it. When the single right region is visible, the combined
        B3 cross-clamp :meth:`_plan_dock_widths` is used so ``chart_area`` keeps
        its ~400px minimum and enlarging one dock forces the other to shrink
        (AC-D18.5); when it is hidden, only the watchlist rule applies (D17).

        D44: the watchlist body's collapse state is read into a dedicated local
        (``watchlist_collapsed``) and honoured in both branches — a collapsed
        dock sits at its thin bar and the 150px expanded minimum does not apply;
        ``self._watchlist_width`` keeps tracking the expanded width.

        ``requested_left`` / ``requested_right`` are the widths the user is
        dragging toward; ``None`` means "clamp whatever the dock currently is"
        (the drag/resize path). ``resizeDocks`` is issued only when a computed
        size differs from the dock's current width by more than 1px, and
        re-entrant invocations are suppressed by ``_applying_dock_widths`` so an
        applied resize cannot recurse or jitter (AC-D17.6 / T49-T07).

        Returns the applied (clamped) watchlist width. Never raises.
        """
        # Q-66: every deferred/resize/clamp entry point also normalizes the
        # toolbar's horizontal offset (unless the user deliberately scrolled).
        self._reset_toolbar_scroll_if_untouched()
        if getattr(self, "_applying_dock_widths", False):
            return getattr(self, "_watchlist_width", WATCHLIST_MIN_WIDTH)
        dock = getattr(self, "watchlist_dock", None)
        if dock is None:
            return getattr(self, "_watchlist_width", WATCHLIST_MIN_WIDTH)
        self._applying_dock_widths = True
        try:
            chart_area = self._chart_area_width()
            current_left = dock.width()
            base_left = current_left if requested_left is None else int(requested_left)

            # D44: the watchlist body's own collapse state — a *new* local, never
            # the ``collapsed`` below (that one is the RIGHT REGION's state). While
            # collapsed the left dock is fixed at its thin bar and the 150px
            # expanded minimum does not apply.
            try:
                watchlist_collapsed = bool(self.watchlist_panel.is_collapsed())
            except Exception as exc:
                # Q-43: layout probe best-effort — logged, expanded assumed.
                _LOG.debug("Watchlist collapse probe failed: %s: %s",
                           type(exc).__name__, exc)
                watchlist_collapsed = False
            self._sync_watchlist_min_width(watchlist_collapsed)

            right_dock = getattr(self, "right_dock", None)
            collapsed = bool(getattr(self, "_right_region_collapsed", False))
            # D21.13: a fully-collapsed region (both panels hidden) is treated as
            # hidden for the cross-clamp — it reserves no chart-area budget, so
            # the watchlist regains its own cap. The dock itself is pinned to the
            # button strip below.
            use_right = (
                self._right_dock_available()
                and right_dock is not None
                and not collapsed
            )

            if use_right:
                current_right = right_dock.width()
                if (
                    requested_right is None
                    and getattr(self, "_right_launch_pending", False)
                ):
                    # S-P23-16: the one-shot launch request. Consumed by the
                    # first clamp that actually plans the region (every earlier
                    # call runs before the dock area is laid out), so a stale
                    # pre-resize width can never stomp it.
                    self._right_launch_pending = False
                    requested_right = int(
                        getattr(self, "_right_launch_width",
                                OptionSpreadsPanel.PREFERRED_WIDTH)
                    )
                base_right = (
                    current_right
                    if requested_right is None
                    else int(requested_right)
                )
                plan_left, plan_right = self._plan_dock_widths(
                    chart_area, base_left, base_right,
                    left_collapsed=watchlist_collapsed,
                )
                # D44/AC-D44.2: ``_watchlist_width`` tracks the *expanded* width
                # (the one restored on un-collapse), so it is never overwritten
                # with the collapsed width.
                if not watchlist_collapsed:
                    self._watchlist_width = plan_left
                self._right_dock_width = plan_right
                # Both docks are passed together whenever anything changes:
                # ``resizeDocks`` distributes slack among the *listed* docks, so
                # resizing only one would hand it all the leftover space and
                # overshoot the cap. Listing both with their exact planned sizes
                # keeps each dock at its plan value.
                if (
                    abs(current_left - plan_left) > 1
                    or abs(current_right - plan_right) > 1
                ):
                    self._resize_docks_guarded(
                        [dock, right_dock], [plan_left, plan_right]
                    )
            else:
                # D44: the collapsed/expanded width rule is the pure helper's
                # (single source of truth) — collapsed fixes the thin bar,
                # expanded applies today's max(WATCHLIST_MIN_WIDTH, min(base, cap)).
                desired = plan_watchlist_width(
                    chart_area, base_left, collapsed=watchlist_collapsed
                )
                if not watchlist_collapsed:
                    self._watchlist_width = desired
                if collapsed and right_dock is not None:
                    # D21.13: pin the collapsed region to its button strip in the
                    # same resize so the chart keeps the reclaimed width.
                    collapsed_w = getattr(
                        self, "_right_dock_collapsed_min_width",
                        RIGHT_DOCK_COLLAPSED_MIN_WIDTH,
                    )
                    if (
                        abs(current_left - desired) > 1
                        or abs(right_dock.width() - collapsed_w) > 1
                    ):
                        self._resize_docks_guarded(
                            [dock, right_dock], [desired, collapsed_w]
                        )
                elif abs(current_left - desired) > 1:
                    self._resize_docks_guarded([dock], [desired])
        except Exception as exc:
            # Q-43: clamp-apply best-effort — logged, widths already read.
            _LOG.debug("Dock-width clamp apply failed: %s: %s",
                       type(exc).__name__, exc)
        finally:
            self._applying_dock_widths = False
        return self._watchlist_width

    def _resize_docks_guarded(self, docks, sizes) -> None:
        """Issue ``resizeDocks`` with the acquired splitter's signals blocked.

        The dock-area splitter is normally not reachable via PyQt6's public API
        (see ``_acquire_dock_splitter``); when it was acquired, block its signals
        for the duration of the resize so the programmatic change cannot
        re-enter ``_apply_dock_widths``.
        """
        splitter = getattr(self, "_dock_splitter", None)
        blocked = False
        if splitter is not None:
            try:
                splitter.blockSignals(True)
                blocked = True
            except Exception as exc:
                # Q-43: teardown/layout guard best-effort — logged.
                _LOG.debug("Splitter blockSignals(True) failed: %s: %s",
                           type(exc).__name__, exc)
                blocked = False
        try:
            self.resizeDocks(docks, sizes, Qt.Orientation.Horizontal)
        finally:
            if blocked:
                try:
                    splitter.blockSignals(False)
                except Exception as exc:
                    _LOG.debug("Splitter blockSignals(False) failed: %s: %s",
                               type(exc).__name__, exc)

    def _acquire_dock_splitter(self):
        """Defensively obtain the dock-area internal ``QSplitter`` (D17 risk).

        Qt's ``QMainWindowLayout`` owns the dock-area splitter at the C++ level
        and it is **not** exposed as a ``QSplitter`` in PyQt6's object tree
        (``findChildren(QSplitter)`` only finds the chart's own vertical
        splitter). Picking that one would wire the watchlist clamp to chart
        layout changes — wrong. So a candidate is only accepted when it actually
        governs the watchlist dock: it must not belong to the ``ChartPanel`` and
        one of its sections must be the dock's ancestor chain. In practice this
        returns ``None`` on the current PyQt6, and the event-filter fallback
        (``eventFilter``) carries the live clamp. The connection is still
        attempted so a future Qt that *does* expose the splitter is covered.
        """
        try:
            for splitter in self.findChildren(QSplitter):
                if splitter is getattr(self.chart_panel, "_splitter", None):
                    continue
                if self._splitter_contains_watchlist(splitter):
                    try:
                        splitter.splitterMoved.connect(self._on_dock_splitter_moved)
                    except Exception as exc:
                        # Q-43: splitter wiring best-effort — logged, skipped.
                        _LOG.debug("Dock splitter wiring failed: %s: %s",
                                   type(exc).__name__, exc)
                        continue
                    return splitter
        except Exception as exc:
            # Q-43: splitter acquisition best-effort — logged, fallback used.
            _LOG.debug("Dock splitter acquisition failed: %s: %s",
                       type(exc).__name__, exc)
        return None

    def _splitter_contains_watchlist(self, splitter) -> bool:
        """True when ``splitter`` has a section that contains the watchlist dock."""
        try:
            for i in range(splitter.count()):
                widget = splitter.widget(i)
                if widget is None:
                    continue
                if widget is self.watchlist_dock:
                    return True
                if widget.isAncestorOf(self.watchlist_dock):
                    return True
        except Exception as exc:
            # Q-43: splitter probe best-effort — logged, treated as no-match.
            _LOG.debug("Splitter watchlist probe failed: %s: %s",
                       type(exc).__name__, exc)
            pass
        return False

    def _deferred_dock_setup(self) -> None:
        """Post-``show()`` normalize + deferred splitter acquisition (D17).

        Runs once the event loop has laid the window out: acquires the
        dock-area splitter if Qt exposes it, then re-applies the persisted width
        clamped for the now-real chart area. Swallows all exceptions so a
        Qt-version-dependent wiring path can never break window start-up.
        """
        try:
            if getattr(self, "_dock_splitter", None) is None:
                self._dock_splitter = self._acquire_dock_splitter()
            # Re-apply the persisted request (not just the provisional clamp) so
            # the restore honours AC-D17.4 against the now-real chart area. The
            # right dock's request is the panel's preferred width, clamped here
            # through the unchanged ``plan_dock_widths`` clamp once (AC-D65.9).
            self._apply_dock_widths(
                requested_left=getattr(
                    self, "_persisted_watchlist_width", DEFAULT_WATCHLIST_WIDTH
                ),
                requested_right=getattr(
                    self, "_right_launch_width", OptionSpreadsPanel.PREFERRED_WIDTH
                ),
            )
            # The region's own ``visibilityChanged`` clamp is queued by the same
            # first layout pass and reads the dock's *pre-resize* width; the
            # one-shot ``_right_launch_pending`` request above is what keeps it
            # from pinning the region to that stale value.
            # Q-66: the layout is now real — force the toolbar back to its left
            # edge unless the user has deliberately scrolled it.
            self._reset_toolbar_scroll_if_untouched()
        except Exception as exc:
            # Q-43: deferred setup best-effort — logged, start-up continues.
            _LOG.debug("Deferred dock setup failed: %s: %s",
                       type(exc).__name__, exc)

    def _on_right_dock_visibility_changed(self, _visible: bool) -> None:
        """Re-clamp after the right region is shown/hidden.

        A dock's ``visibilityChanged`` fires before the main layout has
        re-assigned the central widget's new width, so the apply is deferred
        until the layout settles. Hiding the region lets the watchlist regain its
        own cap (D17), so the *persisted/requested* width is re-honoured rather
        than the momentarily-clamped width; showing it re-applies the B3
        cross-clamp. Several deferred passes are used because a single
        event-loop turn can still see the dock as visible and the old chart area.
        """
        requested = getattr(self, "_persisted_watchlist_width", None)
        self._deferred_dock_clamp(requested, passes=8)

    def _deferred_dock_clamp(self, requested_left, passes: int = 8) -> None:
        """Apply the shared clamp over deferred event-loop turns until settled.

        A dock's ``visibilityChanged`` fires before the layout has re-assigned the
        central widget's width, so a single apply can read a stale chart area and
        the applied resize can itself change that area. Each pass is therefore
        followed by another until the dock widths are self-consistent with the
        chart area they leave behind (or ``passes`` is exhausted). Hiding the
        region lets the watchlist regain its own cap; showing it re-applies the
        B3 cross-clamp.
        """
        def _pass(remaining: int):
            try:
                self._apply_dock_widths(requested_left=requested_left)
            except Exception as exc:
                # Q-43: deferred clamp pass best-effort — logged.
                _LOG.debug("Deferred dock clamp pass failed: %s: %s",
                           type(exc).__name__, exc)
            if remaining > 1 and not self._dock_widths_consistent():
                QTimer.singleShot(0, lambda: _pass(remaining - 1))

        QTimer.singleShot(0, lambda: _pass(passes))

    def _dock_widths_consistent(self) -> bool:
        """True when the applied dock widths self-consistently match the chart area.

        The comparison is *predictive*: applying a width ``L`` leaves the chart
        area at ``T - L`` (with ``T`` the invariant chart-plus-docks width), so
        the width is settled when it equals its own cap for the chart area it
        would produce. This avoids reading a chart area that Qt has not yet
        re-laid-out after the previous ``resizeDocks``.

        D44: the check is collapsed-aware — a collapsed watchlist is settled when
        its width equals the collapsed width (``plan_left`` /
        :data:`ui.dock_layout.WATCHLIST_COLLAPSED_WIDTH`), so the deferred clamp
        does not spin against the 150px expanded rule.
        """
        try:
            ca = self._chart_area_width()
            try:
                watchlist_collapsed = bool(self.watchlist_panel.is_collapsed())
            except Exception as exc:
                # Q-43: layout probe best-effort — logged, expanded assumed.
                _LOG.debug("Watchlist collapse probe failed: %s: %s",
                           type(exc).__name__, exc)
                watchlist_collapsed = False
            if self._right_dock_available() and not getattr(
                self, "_right_region_collapsed", False
            ):
                plan_left, plan_right = self._plan_dock_widths(
                    ca, self.watchlist_dock.width(), self.right_dock.width(),
                    left_collapsed=watchlist_collapsed,
                )
                if watchlist_collapsed:
                    return (
                        abs(self.watchlist_dock.width() - plan_left) <= 1
                        and self.right_dock.width() == plan_right
                    )
                return self.right_dock.width() == plan_right and (
                    ca - plan_left - plan_right >= CHART_MIN_WIDTH - 1
                )
            if watchlist_collapsed:
                return (
                    abs(self.watchlist_dock.width() - WATCHLIST_COLLAPSED_WIDTH)
                    <= 1
                )
            invariant = ca + self.watchlist_dock.width()
            return self._watchlist_width == watchlist_max_width(
                invariant - self._watchlist_width
            )
        except Exception as exc:
            # Q-43: consistency probe best-effort — logged, assumed settled
            # so the deferred clamp does not spin.
            _LOG.debug("Dock-width consistency probe failed: %s: %s",
                       type(exc).__name__, exc)
            return True

    def _on_dock_splitter_moved(self, pos: int, index: int) -> None:
        """``QSplitter.splitterMoved`` hook: clamp live during the drag (AC-D17.3)."""
        self._apply_dock_widths()

    def _on_dock_drag_event(self) -> None:
        """Event-filter fallback clamp while the dock handle is being dragged.

        Called from :meth:`eventFilter` on the watchlist dock for the mouse
        move/release sequence, so the cap binds **during** the drag even when the
        dock-area internal splitter cannot be acquired. The apply is deferred
        with a coalescing single-shot because an event filter runs *before* the
        dock consumes the drag, so the dock width is only settled on the next
        event-loop turn.
        """
        self._schedule_dock_clamp()

    def _schedule_dock_clamp(self) -> None:
        """Coalesce deferred ``_apply_dock_widths`` calls (one per event loop turn)."""
        if getattr(self, "_dock_clamp_scheduled", False):
            return
        self._dock_clamp_scheduled = True

        def _run():
            self._dock_clamp_scheduled = False
            try:
                self._apply_dock_widths()
            except Exception:
                pass

        QTimer.singleShot(0, _run)

    def eventFilter(self, obj, event):
        # D17/D18: fallback enforcement for the dock-area splitter on both dock
        # regions. ``resizeDocks`` cannot re-enter us (guard), and this only
        # observes — never consumes — the drag events.
        try:
            if obj is getattr(self, "_toolbar_viewport", None):
                if event.type() == QEvent.Type.Wheel:
                    # Q-66: wheel input on the toolbar is deliberate scrolling;
                    # never undo it on a later resize.
                    self._mark_toolbar_user_scrolled()
            if obj is getattr(self, "watchlist_dock", None) or obj is getattr(
                self, "right_dock", None
            ):
                et = event.type()
                if et in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease):
                    self._on_dock_drag_event()
        except Exception:
            pass
        return super().eventFilter(obj, event)

    def changeEvent(self, event):
        """Full-screen / window-state normalize (D18, AC-D18.1).

        No ``showFullScreen`` is added (PA-D17D18-5): full screen remains an
        OS/WM state. When the window state changes — in particular into/out of
        full screen — the right region's cap is re-applied against the now-real
        window rect via a deferred one-shot, so the region is laid out on-screen
        with a non-zero width without manual repositioning.
        """
        super().changeEvent(event)
        try:
            if event.type() == QEvent.Type.WindowStateChange:
                self._schedule_dock_clamp()
        except Exception:
            pass

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # D17/D18 Phase 2/4: re-clamp in *both* directions on any window resize
        # (the shared ``_apply_dock_widths`` shrinks over-cap widths and never
        # lets either dock fall below its minimum).
        try:
            if getattr(self, "watchlist_dock", None) is not None:
                self._apply_dock_widths()
        except Exception:
            pass

    def _on_watchlist_row_double_clicked(self, symbol: str):
        """D14: load the double-clicked symbol exactly like Load Chart."""
        connected = False
        try:
            connected = bool(self.ib_client.connected)
        except Exception:
            connected = False
        decision = should_load_on_double_click(
            getattr(self, "_current_symbol", ""), symbol, connected
        )
        if decision == "noop_disconnected":
            self.status_bar.showMessage("Disconnected — cannot load chart.", 3000)
            return
        if decision != "load":
            return
        self.symbol_input.setText((symbol or "").strip().upper())
        self.load_chart()

    # ── Extended Hours / Timezone slots ────────────────────────────────────────

    @staticmethod
    def _ext_hours_label(enabled: bool) -> str:
        """D21.3: toolbar label for the extended-hours state.

        ON (extended hours) -> "Ext Hours"; OFF (regular trading hours) -> "RTH".
        """
        return "Ext Hours" if enabled else "RTH"

    def _on_ext_hours_toggled(self, enabled: bool):
        """Relabel and reload chart with/without extended hours when toggled."""
        self.ext_hours_btn.setText(self._ext_hours_label(enabled))
        if self._current_symbol:
            self.status_bar.showMessage(
                f"Extended hours: {'ON' if enabled else 'OFF'} — reloading chart…", 3000
            )
            self.load_chart()

    def _on_tz_changed(self, label: str):
        """Change chart x-axis timezone (S-P22-2 live apply leg).

        The choice fans out to the main view plus every open pop-out view
        (one ``set_timezone`` call per view — pop-outs are separate page
        instances) and persists in QSettings for startup restore. The
        toggle never refetches: re-label is T3's format + re-render pass.
        """
        if label == "Eastern Time":
            self._tz_offset = _eastern_offset()
        else:  # UTC
            self._tz_offset = 0
        self._tz_mode = label
        self._chart_call("set_timezone", label)
        for popout in list(self._popouts):
            setter = getattr(
                getattr(popout, "chart", None), "set_timezone", None)
            if callable(setter):
                setter(label)
        self._settings.setValue(TIMEZONE_SETTING_KEY, label)
        self.status_bar.showMessage(f"Timezone: {label}", 3000)

    # ── Alarm overlay slots ───────────────────────────────────────────────────

    def _on_alarm_create_requested(self, price: float):
        if not self._current_symbol:
            return
        self.alarm_mode_btn.setChecked(False)
        # D21.10 / AC-D21.10.1-5: chart-click path only. Pre-fill the clicked
        # level (``initial_price``); keep the current market price separate so
        # the dialog can default the condition against the alarm price. A yellow
        # dashed preview line is drawn at the clicked level, follows the price
        # spinbox live, and is removed on every close path — after Add,
        # ``_reload_current_alarms`` draws the real alarm line in its place.
        dialog = AlarmDialog(
            self._current_symbol,
            self._last_chart_price,
            self,
            initial_price=price,
        )
        dialog.alarms_changed.connect(self._reload_current_alarms)
        self.chart_panel.show_alarm_preview(price)
        dialog.price_input.valueChanged.connect(
            self.chart_panel.update_alarm_preview
        )
        try:
            dialog.exec()
        finally:
            self.chart_panel.hide_alarm_preview()
        self._reload_current_alarms()

    def _on_alarm_moved(self, alarm_id: int, price: float):
        AlarmStore.set_price(alarm_id, price)
        self._reload_current_alarms()

    def _on_alarm_mute_toggled(self, alarm_id: int, sound: bool):
        AlarmStore.set_sound(alarm_id, sound)
        self._reload_current_alarms()

    def _on_alarm_rearm_requested(self, alarm_id: int):
        AlarmStore.rearm(alarm_id)
        self._reload_current_alarms()

    def _on_alarm_delete_requested(self, alarm_id: int):
        AlarmStore.delete(alarm_id)
        self._reload_current_alarms()
        self.status_bar.showMessage("Alarm deleted.", 2000)

    #: D28.5: bound for joining the ibkr-reader thread at close.
    READER_JOIN_TIMEOUT_S = 5.0

    def closeEvent(self, event):
        # D28.5: idempotent — a second closeEvent after teardown is a no-op.
        if self._closing:
            event.accept()
            return
        self._closing = True
        # D85 / S-P28-3: close the pop-outs FIRST — immediately after the
        # latch and BEFORE the session teardown loop. ORDER MATTERS: each
        # pop-out's own close path releases the one RT hold it acquired and
        # detaches its view from the session it references, so that session
        # must still be alive; tearing sessions down first would leave every
        # pop-out closing against a dead session. Iterate a COPY (R176) —
        # detach() unregisters the window while we iterate — and run each
        # close in its own guard so one raising close (Journey 75's edge)
        # never skips the rest or escapes closeEvent. The registry empties by
        # construction (detach's ``finally`` unregisters); the belt in the
        # except covers a close that raised before reaching it.
        for popout in list(self._popouts):
            try:
                popout.close()
            except Exception as exc:
                _LOG.debug(
                    "Pop-out close failed during main-window close: "
                    "%s: %s",
                    type(exc).__name__,
                    exc,
                )
                self._unregister_popout(popout)
        # Explicit teardown order: persist prefs → cancel lookups → disarm
        # timers → cancel subs → disconnect → join reader → clear UI.
        # Persist watchlist dock width (D13/D17): re-clamp to the current
        # chart-area cap before saving so an over-cap width cannot leak into
        # the next session (AC-D17.4).
        try:
            if getattr(self, "watchlist_dock", None) is not None:
                self._apply_dock_widths()
                self._watchlist_width = save_watchlist_width(
                    self._settings, self._watchlist_width, self._chart_area_width()
                )
        except Exception:
            pass
        # Cancel in-flight contract lookups so no stale result resolves
        # an add after the widgets are gone.
        try:
            self._contract_lookup.cancel_all()
        except Exception:
            pass
        # Disarm retry timers, then teardown every session (cancels RT +
        # wave, disarms watchdog, advances generation). Sessions stay
        # registered (torn down) so post-close test seams can still reach
        # them.
        try:
            self._rt_retry_timer.stop()
        except Exception:
            pass
        for session in list(self._sessions.values()):
            session._history_generation += 1
            session.teardown()
        self._primary_session = None
        self._rt_hold_acquired = False
        # P14-W2 (S-P14-2): teardown cancels every wave — the indicator for
        # any of them clears exactly once here.
        self.clear_backfill_indicator()
        # Cancel all realtime bar subscriptions across tracked symbols
        self.rt_manager.cancel_all()
        # Disconnect from IBKR, then join the reader thread with a timeout
        # so close never hangs on a wedged socket read.
        try:
            self.ib_client.disconnect()
        except Exception:
            pass
        reader = self._reader_thread
        if reader is not None and reader.is_alive():
            reader.join(timeout=self.READER_JOIN_TIMEOUT_S)
        # Clear watchlist panel
        self.watchlist_panel.clear()
        event.accept()
