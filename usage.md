# NDThinkChart — Usage Guide

> **As of 2026-11-20.** Canonical user guide. Short version: `USAGE.txt` (pointer + quick start).
> Change record: `docs/phase-changelog.md`.

A PyQt6 read-only market-data client for Interactive Brokers TWS that places no orders, with the
**Lightweight Charts** engine (served through an offline QtWebEngine page) and the official `ibapi`.

---

## Prerequisites

- **macOS 11+ (Big Sur)** on Apple Silicon (ARM64)
- **Python 3.11+** (managed via pyenv recommended)
- **Interactive Brokers TWS** installed and running
- **TWS API port 7496** enabled with a **live** TWS login (the app refuses any other port and places no orders; it works against a live TWS session — paper-trading logins are not supported)

---

## Quick Start (Development)

```bash
# 1. Clone / cd into project
cd NDThinkChart

# 2. Create venv and install deps
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-dev.txt
# requirements.txt pins PyQt6-WebEngine to the installed PyQt6 version (the chart
# engine runs on it — it is required, not optional). Keep those two in step
# when you upgrade PyQt6.

# 3. Ensure TWS is running on port 7496
#    TWS → Edit → Global Configuration → API → Settings
#    ✅ Enable ActiveX and Socket Clients
#    Socket port: 7496
#    ✅ Allow connections from localhost only

# 4. Run the app
QT_QPA_PLATFORM=offscreen python main.py   # headless (CI)
python main.py                              # normal GUI
```

---

## Production Build (macOS .app)

```bash
# 1. Install PyInstaller
pip install pyinstaller

# 2. Build the .app bundle
pyinstaller --windowed --onedir \
  --name "NDThinkChart" \
  --osx-bundle-identifier com.ndthinkchart.app \
  --add-data "config/theme.qss:config" \
  main.py

# 3. Find the bundle
open dist/TOS\ Charting.app
```

The bundle is self-contained:
- **Theme**: `Contents/Resources/config/theme.qss`
- **Database**: `~/Library/Application Support/NDThinkChart/charting_app.sqlite3`
- **Logs**: same directory as DB

---

## Configuration (Environment Variables)

| Variable | Default | Description |
|----------|---------|-------------|
| `IBKR_HOST` | `127.0.0.1` | TWS host |
| `IBKR_PORT` | `7496` | TWS live-session socket port; the app refuses any other (configuration check) |
| `IBKR_CLIENT_ID` | `1` | Unique client ID per session |
| `DB_PATH` | `charting_app.sqlite3` | SQLite path (dev); overridden in bundle |
| `NDT_CHART_ENGINE` | ignored (legacy) | Older versions used this to select a chart engine. The app is now Lightweight-Charts-only; the variable is read by nothing that selects a renderer, so setting it has no effect |

```bash
# Example: custom port + client ID
IBKR_PORT=7496 IBKR_CLIENT_ID=123 python main.py
```

---

## Chart Engine

The app renders with **Lightweight Charts (LWC)** through an offline QtWebEngine page behind the
`create_chart_view` seam. The legacy pyqtgraph renderer was removed (P6-T13, owner-approved); there is
no engine switch and no opt-in — one engine, always on.

- `PyQt6-WebEngine` is **required** (it hosts the chart) and must match the installed `PyQt6` version.
- A `NDT_CHART_ENGINE` value left over from an older version is **ignored** — it cannot blank the chart.
- The persisted `chart/engine` QSettings value likewise selects nothing: the `create_chart_view`
  factory always returns the LWC view, the only engine (`ui/chart_view.py::create_chart_view`).
- The LWC assets ship vendored (`chart_assets/lwc/`, v5.2.1) and are bundled with the app, so the chart
  works fully offline.

---

## TWS Setup Checklist

1. **Install TWS** from IBKR website (not IB Gateway)
2. **Login** — live account only. The app connects only to `127.0.0.1:7496` and refuses
   any other port; it is a read-only market-data client that places no orders
   (`config/settings.py::check_live_port` is a configuration check that fails fast
   on any other port — it verifies the configured port, not the account behind it).
   Paper-trading logins are not supported — log in with your live TWS login
3. **Enable API**:
   - Edit → Global Configuration → API → Settings
   - ✅ Enable ActiveX and Socket Clients
   - Socket port: **7496**
   - ✅ Allow connections from localhost only
   - ✅ Read-Only API (optional, for safety)
4. **Market Data Subscriptions** — ensure you have subscriptions for symbols you'll chart (e.g., US Equities, Options)

**Connection badge.** The toolbar badge reports the connection, not the account: while connected it reads
`● Connected` (green). There is no `Live` or `Paper` badge — the account-type label was retired with the
account-summary stream it derived from, and the app only connects to a live TWS session
anyway. When TWS goes away the badge shows
the amber `Monitoring paused — TWS disconnected` described below; a brief drop shows a red `● Disconnected`
until it reconnects.

---

## UI Overview

| Area | Purpose |
|------|---------|
| **Toolbar** | Symbol input, timeframe, chart mode, studies, alarms, drawing tools |
| **Chart Panel** | Candlestick/Hollow/Heikin-Ashi/Line/Area charts with studies, drawings, alarms |
| **Watchlist (Left Dock)** | Symbol list with live ticks; double-click to load chart; collapse to a thin vertical bar via the **Watchlist** header button, click the bar to expand |
| **Option Spreads (Right Dock)** | Display-only SPX 0DTE credit-spread ladder: a Target credit field (0.05–19.95) and an **ON/OFF** switch; shows CCS and PCS rungs; no order entry, close or cancel controls |

---

## Key Workflows

### Load a Chart
1. Type symbol (e.g., `AAPL`) in toolbar
2. Select timeframe (1 min – 1 month, including 1 week and 1 month)
3. Click **Load Chart** or press Enter

While a symbol is charted it also takes a live trade-tick feed, so the forming candle moves with each trade instead of only when a 5-second bar arrives; the arriving 5-second bar completes the candle (the bar owns its span, so volume lands once). One tick feed is held per symbol and released when the last view of that symbol closes; if the market-data line budget is exhausted, the tick feed is refused and the chart keeps updating from the 5-second bars.

### Chart Controls & Pan / Zoom (Phase D101)
1. Four controls sit in the chart's top-right corner, just left of the price scale: **−** zoom out, **+** zoom in, **⌕** the magnifier, and **Reset** (back to the fresh framing for the loaded symbol — Reset also clears any pinned price range and restores autoscale)
2. The **magnifier** is a toggle — with it on, drag a **rectangle** on the chart to zoom into it on **both axes**; while a drag is in progress, `Esc` cancels it and leaves the view where it was. Its highlighted state says whether it is actually on, not merely what was last clicked: if the chart cannot honour the switch, the button does not claim it did
3. A control that cannot act right now reports instead of pretending: while alarm placement is armed, the ⌕ magnifier and the pointer wheel / drag zoom are refused, and the status bar reads `Finish or cancel alarm placement before zooming` for a few seconds (the − / + buttons and the keyboard + / − keys still zoom, so the view can be reframed without leaving placement).
4. The chart's own gestures keep working outside those modes: drag to pan, scroll to zoom, double-click an axis to reset it; with the chart focused, the arrow keys pan, `+` / `-` zoom and `Esc` gives focus back to the app (when no zoom drag is in progress)

### Collapse / Expand the Watchlist (Phase D44)
1. Click the **Watchlist** header button to collapse the dock — it shrinks to a thin vertical bar showing the rotated `WATCHLIST` label
2. Click the bar (or its handle) to expand it back to the width it held before collapsing
3. The collapse state is not persisted — the app always starts with the watchlist expanded

### Pop-out Charts
1. The toolbar **Pop out** button (or Ctrl/Cmd+P) detaches the current ticker into a slim standalone chart window — up to 10 total
2. Pop-outs follow their ticker in real time (bars, studies, zones, lines, alarms stay in sync); every window on a symbol shares that symbol's feeds, so opening another window never adds a subscription — a symbol that is both watched and charted still holds its separate quote, 5-second-bar and trade-tick lines
3. Timeframe, mode and extended-hours are frozen at pop-out time; drawing, alarm placement and study changes happen in the main chart only (pop-outs are read-only views — zoom, pan and crosshair still work)
4. Header context menu toggles always-on-top per window (off by default); pop-outs are restored after an app restart
5. Alarms are evaluated per ticker, so an alarm fires even while the main chart shows a different symbol — including tickers with no visible chart, which are monitored headlessly

### Event Markers (removed — Q-34, commit `1a30d41`)

> The D38 earnings/dividend/split event markers were removed; the chart shows no event markers. The small amber dot above a forming `1 week` / `1 month` candle is a data-completeness marker — not an event marker.

### Volume-Burst Alerts & Symbol Search (Phase D39)
- The search box sits in the watchlist header: type part of a ticker (requests at most ~once per 300ms, up to 16 matches as symbol/security-type/exchange); while disconnected the box is disabled
- A `volume_burst` alarm compares each bar's volume against the typical volume for that time of day (robust median/MAD baseline over the last 30 bars of the same minute-of-day) and fires when the z-score reaches your threshold (default 4.0, minimum 1.0)
- The baseline needs 5 bars before it can evaluate (`warming up (n/5)`); symbols under 1.0 contracts/shares per minute are never evaluated; a fired burst behaves exactly like a price alarm (toast + sound once, re-arm works, headless tickers included)
- Index alarms trade the proxy tape (e.g. SPX watches ES front-month volume) and the baseline resets on futures roll

### TWS Daily Lifecycle (Phase D40)
- When TWS goes away (e.g. overnight close), the badge shows amber `Monitoring paused — TWS disconnected` — never green; while paused no alarm is evaluated and nothing can fire
- Log into TWS in the morning with no app restart: the app reconnects, resubscribes, and resumes monitoring; the status bar reports the gap (e.g. `ES, NQ unmonitored 22:14–09:40`)
- Resume never triggers alarms by itself, and this holds for every drop, brief or long: on reconnect the first tick for each symbol only re-seeds the price and nothing is evaluated on it, the gap is reported as an unmonitored interval on the status bar (as above), and an alarm fires only once a later live price crosses its level; a brief intraday drop still reconnects in the background with no pause badge

### Weekly & Monthly Timeframes (Phase D48)
- The timeframe picker offers `1 week` (2 years of history) and `1 month` (10 years of history) after `1 day`; daily-and-coarser loads ignore the Ext Hours toggle
- A forming `1 week` or `1 month` candle carries a small amber dot above it whenever the loaded history cannot cover the whole period — its open/high/low/close/volume are then the aggregate of the bars actually available; the dot disappears once the new period's data covers the period

### Add Studies
1. Click **Studies…** button
2. Enable/disable indicators (SMA, EMA, Bollinger, RSI, MACD, VWAP, etc.)
3. Adjust parameters per study
4. Click **Apply** — cached automatically per symbol/timeframe

### Create Price Alarms
1. Click **Alarms (n)** button or press **Alarm Mode** then click chart
2. Set price, direction (above/below/either), sound, note
3. Alarms persist in DB and evaluate on live ticks

### Drawing Tools
1. Select tool from **Draw** dropdown: Trendline, Horizontal, Zone, Fibonacci, Measure
2. Click chart to place anchor points
3. Click a drawing to select it — its per-kind handles appear (endpoints for Trendline/Fibonacci/Measure, price handle for Horizontal, corners/edges for Zone); clicking empty chart deselects and hides the handles
4. Drag the drawing body to move it, or drag a handle to reshape it (fib levels and the measure readout recompute from the new geometry)
5. Right-click drawing → **Delete**; a locked drawing (via **Sets…**) offers no draggable handle — selection shows highlight only — and refuses drag and delete, while color/style changes stay allowed
6. Press Esc mid-drag (or start another action) to cancel — nothing is saved
7. Use **Sets…** to create named groups with color/lock/visibility

### Option Spreads (view-only)
1. Switch the panel **ON** — it resolves today's SPX 0DTE chain and streams the option legs behind a 16-line option budget
   (plus at most one SPX spot line, 17 lines in total)
2. Type a **Target** credit between 0.05 and 19.95 and press Enter — the ladder steps toward the listed 20-wide credit
   spread in 5-point moves, one step per evaluation, and stops when the credit is inside one tick's band of the Target
3. The two tables read out the CCS and PCS rungs (name, bid, ask, greeks) — the panel is display-only: there is no
   right-click action, no close/flatten control and no order entry, and the ON/OFF state is never persisted
4. Switch **OFF** to release every leg; to place, close or cancel anything, do it in **TWS** — the app places, cancels
   and closes nothing
5. **On a disconnect** the quotes keep their last values, each cell flagged STALE (the cell tooltip reads `STALE`), and
   the ladder freezes: the walk takes no step while frozen and nothing is cancelled. On reconnect the app replays the
   option legs and the ladder resumes from the same anchor — a fresh quote clears that leg's STALE flag, and a leg
   still silent 3 seconds after reconnect triggers the single re-seed
6. **No 0DTE expiry today** — when today's SPXW chain lists no 0DTE expiry (a weekend or holiday), the panel shows the
   explicit empty state `No 0DTE expiry today` with zero option lines; it never falls back to another expiry. After
   16:15 ET the chain is closed for the day and the panel instead shows `0DTE chain closed (after 16:15 ET)` with empty
   ladders

---

## Database

- **Dev**: `./charting_app.sqlite3` (project root)
- **Bundle**: `~/Library/Application Support/NDThinkChart/charting_app.sqlite3`
- **Override**: set the `DB_PATH` env var to point at another SQLite file (honoured via `config/paths.py::get_db_path`)

Tables:
- `bars` — cached historical data
- `watchlist` — persisted symbol list
- `alarms` — price alerts
- `drawings` / `drawing_groups` — chart annotations
- `studies` — per-symbol study configs
- The D65 portfolio tables (`positions`, `trade_groups`, `position_group_map`) are gone: the account/position stack was
  removed in P23, so a pre-P23 database has them dropped the first time this version opens it (after a verified backup
  copy is written) and a fresh database never creates them. The pre-drop copy goes to
  `~/Library/Application Support/NDThinkChart/backups/` as `charting_app_pre-D65_<YYYYMMDD-HHMMSS>.sqlite3`; verification
  (an integrity check plus the three tables and their row counts) must pass before the drop runs — if it fails, all three
  tables and their rows stay intact and the drop is retried on the next open

---

## Testing

```bash
# Full suite -- run it for the current total (~75s offscreen)
.venv/bin/python -m pytest tests/ -v

# Core logic tests only (~0.2s)
.venv/bin/python -m pytest tests/test_indicator_service.py tests/test_gap_vix_service.py \
  tests/test_ict_service.py tests/test_alarm_service.py tests/test_bar_aggregator.py \
  tests/test_ui_smoke.py -v
```

All tests run **offscreen** (no display required) and **without TWS**.

---

## Troubleshooting

| Issue | Fix |
|-------|-----|
| "Connection refused" | Verify TWS running, port 7496, API enabled |
| "Client ID already in use" | Change `IBKR_CLIENT_ID` env var |
| Theme not loading | Ensure `config/theme.qss` bundled (`pyinstaller --add-data`) |
| DB permission error | Check `~/Library/Application Support/NDThinkChart/` writable |
| Duplicate bars after reconnect | Fixed — `_last_pushed_ts` guard in `BarAggregator` |
| `ModuleNotFoundError: ibapi` | `pip install -r requirements.txt` (the dist is `ibapi-latest`, which provides the `ibapi` module) |

---

## Architecture Notes

- **Pure logic services** (`services/*.py`) — no Qt, no I/O, fully tested
- **IBKR layer** (`ibkr/*.py`) — `IBApiClient` (EWrapper/EClient), pacing, subscriptions
- **Data layer** (`data/*.py`) — SQLite, cache, models, aggregation
- **UI layer** (`ui/*.py`) — PyQt6 widgets, docks, and the chart behind the
  `create_chart_view` seam (Lightweight Charts only — the legacy pyqtgraph renderer was removed)
- **Reconnect hardening** (D27.3) — connection state machine (DISCONNECTED /
  CONNECTING / CONNECTED / RECONNECTING); `_do_reconnect` re-issues the real
  `EClient.connect` with the stored host/port/clientId on exponential backoff
  (the poll timer does not re-arm while a reconnect is pending); live
  subscriptions are type-tagged in `SubscriptionManager` and replayed with
  rebound reqIds — chart RT bars via the registry replay,
  watchlist market-data via `_restore_watchlist`'s clear+re-add

---

## Safety

- **Port guard: only 7496 (configuration check)** — the app refuses to start on any other port; it is a read-only market-data client that places no orders, and the check verifies the configured port only, not the TWS account behind it (paper-trading logins are not supported — see `config/settings.py::check_live_port`)
- **No order entry in the app** — the app places, cancels and closes nothing; place, cancel and close orders in TWS
- **Read-Only API** recommended in TWS for extra safety

---

## Support

- Check `docs/phase-changelog.md` for the phase-by-phase change record
  (`PENDING_IMPLEMENTATION_PLAN.md`, the old Phases 1-10 roadmap, was deleted 2026-10-15)
- For the current status of known limitations, see the Troubleshooting table above
  and `docs/phase-changelog.md`
- Run `.venv/bin/python -m pytest` to verify environment
- TWS must be running before app launch