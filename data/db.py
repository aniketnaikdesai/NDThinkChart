"""SQLite schema and the app's single connection.

``yfinance_events_cache`` is retained but **unused**: the D38 corporate-event
feature was its only reader and has been removed. The table is left in place
deliberately — a stale table is cheaper than a schema change — so nothing
reads or writes it any more.
"""

import logging
import sqlite3
from datetime import datetime, timezone

from config import paths
from data import db_backup

_LOG = logging.getLogger(__name__)

# D115.4 / S-P33-3: the one-shot marker for the contaminated learned-cache
# purge. A learned table cannot express "already purged" by its own state (it
# legitimately refills), so this key is the record that the purge ran.
_VOLUME_BASELINE_PURGE_KEY = "volume_baseline_purge_v1"


class DB:
    def __init__(self):
        # ESC-043 limb 2: refuse to open the owner's user-space production DB
        # from a process that has not opted in as the real application. With
        # DB_PATH unset, paths.get_db_path() resolves to the user-space
        # production DB (~/Library/Application Support/NDThinkChart/...); only
        # main.py opts in. A forgotten DB_PATH in an offscreen/REPL probe fails
        # loudly here -- before sqlite3.connect -- instead of writing the
        # owner's real database (architecture S12).
        if paths.uses_production_db() and not paths.is_production_db_opted_in():
            raise RuntimeError(
                "Refusing to open the user-space production database "
                f"({paths.production_db_path()}) because DB_PATH is unset and "
                "this process has not opted in as the real application. "
                "Non-app processes (offscreen probes, REPL, scripts) must "
                "export DB_PATH to a temp file before importing the app; the "
                "real app opts in via config.paths.opt_in_production_db() "
                "(called from main.py)."
            )
        # Use paths.get_db_path() for production (user-space) and dev (local)
        self.db_path = paths.get_db_path()
        # Ensure parent directory exists
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # D86 / S-P28-5: one entry per migration this open skipped because a
        # machine condition (an unverifiable backup) made it unsafe. Set before
        # _init_schema so the migration can record into it; main() shows each
        # one once a dialog can exist, and it is never persisted.
        self.startup_notices: list[str] = []
        self.conn = sqlite3.connect(self.db_path, check_same_thread=True)
        self._init_schema()

    def _init_schema(self):
        schema = """
        -- D42 / S16: mode-aware bars key. ext_hours (0/1) is part of the
        -- primary key so an RTH load can never read ETH bars as coverage
        -- (AC-D16.9 / AC-D16.8's mode-isolation clause). Default 1 matches
        -- the app default (Ext Hours ON).
        CREATE TABLE IF NOT EXISTS bars (
            symbol TEXT NOT NULL,
            timeframe TEXT NOT NULL,
            ext_hours INTEGER NOT NULL DEFAULT 1,
            ts INTEGER NOT NULL,
            open REAL, high REAL, low REAL, close REAL, volume REAL,
            PRIMARY KEY (symbol, timeframe, ext_hours, ts)
        );
        CREATE TABLE IF NOT EXISTS watchlist (
            symbol TEXT PRIMARY KEY,
            category TEXT NOT NULL,
            sort_order INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS alarms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            price REAL NOT NULL,
            direction TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            triggered INTEGER NOT NULL DEFAULT 0,
            triggered_at INTEGER,
            sound INTEGER NOT NULL DEFAULT 1,
            note TEXT
        );
        CREATE TABLE IF NOT EXISTS zones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            price_low REAL NOT NULL,
            price_high REAL NOT NULL,
            kind TEXT NOT NULL,
            label TEXT,
            color TEXT,
            visible INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS drawing_groups (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            name TEXT NOT NULL,
            seq_number INTEGER NOT NULL,
            color TEXT,
            visible INTEGER NOT NULL DEFAULT 1,
            locked INTEGER NOT NULL DEFAULT 0,
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS drawings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            kind TEXT NOT NULL,
            payload TEXT NOT NULL,
            color TEXT,
            label TEXT,
            group_id INTEGER REFERENCES drawing_groups(id)
        );
        CREATE TABLE IF NOT EXISTS studies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            type TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            params TEXT NOT NULL
        );
        -- D24.9: pop-out window persistence (additive; restored on launch).
        CREATE TABLE IF NOT EXISTS popouts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            timeframe TEXT NOT NULL,
            mode TEXT NOT NULL,
            ext_hours INTEGER NOT NULL DEFAULT 1,
            geometry TEXT NOT NULL DEFAULT '{}',
            updated_at INTEGER NOT NULL
        );
        -- D38: yfinance event cache (38b.1). One row per symbol: JSON list of
        -- corporate events (earnings/dividends/splits), 24h TTL (6h for
        -- near-term events). failed_at marks the last failed fetch with no
        -- usable cache -> the explicit "event data unavailable" state.
        CREATE TABLE IF NOT EXISTS yfinance_events_cache (
            symbol TEXT NOT NULL PRIMARY KEY,
            fetched_at REAL NOT NULL DEFAULT 0,
            failed_at REAL NOT NULL DEFAULT 0,
            payload TEXT NOT NULL DEFAULT '[]'
        );
        -- D39: volume-burst baseline (39.2). One row per (resolved contract,
        -- time-of-day bucket): robust median/MAD over <=30 per-minute volume
        -- samples. The samples JSON is the exact sample set (median/MAD need
        -- the raw values); median/mad/n are the fast read path. Keyed on the
        -- resolved contract (e.g. ESZ6, never bare ES) so a roll can never
        -- compare one contract's volume against another's baseline (C39.2).
        CREATE TABLE IF NOT EXISTS volume_baseline (
            resolved_contract TEXT NOT NULL,
            bucket INTEGER NOT NULL,
            median REAL NOT NULL DEFAULT 0,
            mad REAL NOT NULL DEFAULT 0,
            n INTEGER NOT NULL DEFAULT 0,
            samples TEXT NOT NULL DEFAULT '[]',
            updated_at INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (resolved_contract, bucket)
        );
        -- P33 / D115.4: one-shot migration markers, one row per marker.
        -- The purge below writes the volume-baseline purge key = its
        -- ISO-8601 timestamp. No index, no FK; only reader is the guard.
        CREATE TABLE IF NOT EXISTS app_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
        self.conn.executescript(schema)
        self._migrate_schema()
        self.conn.commit()

    def _migrate_schema(self):
        alarm_columns = self._table_columns("alarms")
        if "created_at" not in alarm_columns:
            self.conn.execute("ALTER TABLE alarms ADD COLUMN created_at INTEGER")
        # D39.3: volume_burst alarm kind — additive columns; price alarms
        # untouched. kind defaults to 'price', params to '{}' (JSON).
        if "kind" not in alarm_columns:
            self.conn.execute(
                "ALTER TABLE alarms ADD COLUMN kind TEXT NOT NULL DEFAULT 'price'"
            )
        if "params" not in alarm_columns:
            self.conn.execute(
                "ALTER TABLE alarms ADD COLUMN params TEXT NOT NULL DEFAULT '{}'"
            )
        # D65 / AC-D65.18: the position/trade-group substrate is retired, so
        # its three tables are dropped once and never created again (the DDL
        # is gone from _init_schema above). The drop is irreversible: a
        # verified copy of the database must exist first, and a failed
        # verification aborts the whole drop, leaving all three tables and
        # their rows intact for a retry on the next open. Order is child
        # first: position_group_map and positions both reference trade_groups.
        #
        # D86 / S-P28-5: "aborts the drop" no longer means "kills the process".
        # A backup that cannot be verified is a machine condition (read-only
        # volume, full disk), and this ran at import — before QApplication and
        # before any dialog could exist. The verified-copy rule stays absolute
        # (no drop without a verified copy; there is no force-drop path); the
        # failure to prove the copy stops being fatal: record exactly one
        # notice, keep the three inert tables, and start.
        _retired_tables = ("position_group_map", "positions", "trade_groups")
        _existing_tables = {
            row[0]
            for row in self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        if any(table in _existing_tables for table in _retired_tables):
            # Commit the migrations above so the copy is a consistent snapshot
            # of a committed database (no hot journal is needed to read it).
            self.conn.commit()
            try:
                db_backup.backup_before_drop(self.db_path)
            except db_backup.BackupVerificationError as exc:
                self.startup_notices.append(
                    f"Pre-D65 backup of {self.db_path} could not be verified "
                    f"({exc}). The backup directory is "
                    f"{paths.get_user_data_path('backups')}. The retired tables "
                    "position_group_map, positions and trade_groups were kept "
                    "and are inert (never read or written); the drop will be "
                    "retried on the next launch."
                )
            else:
                for _table in _retired_tables:
                    self.conn.execute(f"DROP TABLE IF EXISTS {_table}")
        # D42 / S16 (AR-D42-5): mode-aware bars key. SQLite cannot alter a
        # primary key, so a legacy `bars` table (symbol, timeframe, ts) is
        # rebuilt once with the new key (symbol, timeframe, ext_hours, ts).
        # Guarded by PRAGMA table_info(bars): a fresh DB — already created
        # with the new key above — and every subsequent open are no-ops
        # (idempotent). INSERT OR IGNORE copies every legacy row tagged
        # ext_hours = 1 (ETH, the app's default mode); no row is deleted.
        _tables = {
            row[0]
            for row in self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        if "bars_new" in _tables:
            # A prior open was interrupted mid-rebuild: Python's sqlite3 runs
            # the CREATE outside the implicit DML transaction, so a leftover
            # `bars_new` can survive while the INSERT/DROP/RENAME roll back
            # together. Salvage any rows it holds, then drop it so the
            # rebuild below starts from a clean slate. When `bars` is still
            # legacy the leftover is necessarily empty, so nothing is lost.
            if "ext_hours" in self._table_columns("bars"):
                self.conn.execute(
                    "INSERT OR IGNORE INTO bars SELECT * FROM bars_new"
                )
            self.conn.execute("DROP TABLE bars_new")
        if "ext_hours" not in self._table_columns("bars"):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS bars_new ("
                "symbol TEXT NOT NULL, "
                "timeframe TEXT NOT NULL, "
                "ext_hours INTEGER NOT NULL DEFAULT 1, "
                "ts INTEGER NOT NULL, "
                "open REAL, high REAL, low REAL, close REAL, volume REAL, "
                "PRIMARY KEY (symbol, timeframe, ext_hours, ts))"
            )
            self.conn.execute(
                "INSERT OR IGNORE INTO bars_new "
                "(symbol, timeframe, ext_hours, ts, open, high, low, close, volume) "
                "SELECT symbol, timeframe, 1, ts, open, high, low, close, volume "
                "FROM bars"
            )
            self.conn.execute("DROP TABLE bars")
            self.conn.execute("ALTER TABLE bars_new RENAME TO bars")
        # D41 / S7 (Q49/A69/DG70): the D36 footprint cache feature is removed;
        # drop its table and rows on every open. _migrate_schema() already runs
        # unconditionally here, and IF EXISTS keeps this an idempotent,
        # crash-safe no-op on fresh DBs and after the first drop.
        self.conn.execute("DROP TABLE IF EXISTS footprint_cache")
        # D115.4 / S-P33-3 (A270, Q124): the learned volume_baseline cache was
        # contaminated by samples recorded from more than one timeframe, and a
        # row cannot be attributed to a timeframe, so the whole table is
        # deleted exactly once per database, behind this keyed marker. The
        # marker check comes first: a second open deletes nothing and logs
        # nothing. One transaction carries the delete, its count and the
        # marker; nothing is recomputed or back-filled -- the table re-warms
        # only from real bars via record()/prime_from_bars(). This is a
        # DB-open migration and no bar path can reach it.
        _purged = self.conn.execute(
            "SELECT value FROM app_meta WHERE key = ?",
            (_VOLUME_BASELINE_PURGE_KEY,),
        ).fetchone()
        if _purged is None:
            purged_at = datetime.now(timezone.utc).isoformat()
            with self.conn:
                deleted = self.conn.execute(
                    "SELECT COUNT(*) FROM volume_baseline"
                ).fetchone()[0]
                self.conn.execute("DELETE FROM volume_baseline")
                self.conn.execute(
                    "INSERT INTO app_meta (key, value) VALUES (?, ?)",
                    (_VOLUME_BASELINE_PURGE_KEY, purged_at),
                )
            _LOG.info(
                "Purged %d learned volume_baseline row(s): the cache was "
                "contaminated by mixed-timeframe samples (D115.4), so no row "
                "can be attributed to a timeframe. Nothing was recomputed; "
                "the table re-warms only from real bars via "
                "record()/prime_from_bars(). Marker %s = %s.",
                deleted,
                _VOLUME_BASELINE_PURGE_KEY,
                purged_at,
            )

    def _table_columns(self, table_name: str) -> set[str]:
        cursor = self.conn.cursor()
        cursor.execute(f"PRAGMA table_info({table_name})")
        return {row[1] for row in cursor.fetchall()}

    # ── Watchlist ──────────────────────────────────────────────────────────────

    def get_watchlist(self) -> list[tuple[str, str]]:
        """Return [(symbol, category)] ordered by sort_order."""
        cursor = self.conn.cursor()
        cursor.execute("SELECT symbol, category FROM watchlist ORDER BY sort_order ASC")
        return [(row[0], row[1]) for row in cursor.fetchall()]

    def add_watchlist_symbol(self, symbol: str, category: str = "EQUITIES") -> None:
        """Append a symbol to the watchlist (case-insensitive, idempotent).

        If ``symbol`` is already present under any letter case the existing row
        is left untouched (its category and sort_order are preserved). Otherwise
        a new row is appended with ``sort_order = max(existing) + 1`` (0 when the
        table is empty).
        """
        cursor = self.conn.cursor()
        cursor.execute(
            "INSERT OR IGNORE INTO watchlist (symbol, category, sort_order) "
            "SELECT ?, ?, (SELECT COALESCE(MAX(sort_order), -1) + 1 FROM watchlist) "
            "WHERE NOT EXISTS ("
            "SELECT 1 FROM watchlist WHERE symbol = ? COLLATE NOCASE"
            ")",
            (symbol, category, symbol),
        )
        self.conn.commit()

    def remove_watchlist_symbol(self, symbol: str) -> None:
        """Remove a symbol (case-insensitive) and renumber survivors 0..n-1.

        The remaining rows are renumbered contiguously preserving their relative
        order. Removing a symbol that is not present is a no-op.
        """
        cursor = self.conn.cursor()
        cursor.execute(
            "DELETE FROM watchlist WHERE symbol = ? COLLATE NOCASE", (symbol,)
        )
        if cursor.rowcount == 0:
            self.conn.commit()
            return
        cursor.execute("SELECT rowid FROM watchlist ORDER BY sort_order ASC")
        rowids = [row[0] for row in cursor.fetchall()]
        for new_order, rowid in enumerate(rowids):
            cursor.execute(
                "UPDATE watchlist SET sort_order = ? WHERE rowid = ?",
                (new_order, rowid),
            )
        self.conn.commit()

    def set_watchlist(self, symbols: list[str], category: str = "EQUITIES", sort_order: list[str] | None = None) -> None:
        """Replace the whole watchlist.

        Args:
            symbols: list of symbol strings.
            category: category label for all symbols (default: 'EQUITIES').
            sort_order: optional list of sort-order strings (same length as symbols).
                If not provided, numeric indices are used.
        """
        # D130/S-P33-19: validate before any statement, so a refused replace
        # can never leave the shared connection mid-transaction (the next
        # unrelated commit() would otherwise durably wipe the table), then
        # run the DELETE + inserts as one transaction.
        if sort_order is not None and len(sort_order) != len(symbols):
            raise ValueError("sort_order must have same length as symbols")
        if sort_order is None:
            sort_order = [str(i) for i in range(len(symbols))]
        with self.conn:
            self.conn.execute("DELETE FROM watchlist")
            self.conn.executemany(
                "INSERT OR REPLACE INTO watchlist (symbol, category, sort_order) VALUES (?, ?, ?)",
                [(sym, category, sort_order[i]) for i, sym in enumerate(symbols)],
            )


# Main thread singleton
db = DB()


def startup_notices() -> list[str]:
    """Return what the singleton's open skipped and why (one entry per skip).

    A copy: ``main()`` reads it once at startup, and a caller can never mutate
    the DB's own list. Empty on every normal launch.
    """
    return list(db.startup_notices)
