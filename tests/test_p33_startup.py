"""P33-13 / D123, P33-14 / D125 + D127 — timers, an honest lock, a startup that speaks.

D123 (S-P33-15): ``WatchlistPanel._flash`` reuses one single-shot ``QTimer``
per ``(row, key)`` cell instead of constructing a fresh ``QTimer(self)`` on
every tick. A repeated flash restarts the same object; row removal drops that
row's keys, so the panel holds no timer for a cell that no longer exists.

D125 (S-P33-16): ``instance_lock.acquire`` creates the lock's parent directory
first and classifies ``QLockFile.error()``. ``LockFailedError`` is another live
process (pid/host, the ``DB_PATH`` remedy); any other error is a filesystem
failure that names the lock path and the error and never claims an instance.

D127 (S-P33-17): ``main()`` wraps the DB import, ``startup_notices()`` and
``MainWindow()`` in one guarded block that reports the resolved DB path and the
exception in a single critical dialog, returns non-zero, builds no window and
still unlocks in ``finally``; ``config.paths`` no longer mkdirs at import — the
deferred ``ensure_user_data_dir()`` runs inside the guarded block.

The lock acquisition itself must stay *outside* that guarded ``try``: a
``finally`` must never unlock a lock it did not take.
"""

from __future__ import annotations

import ast
import hashlib
import inspect
import json
import os
import select
import sqlite3
import subprocess
import sys
import textwrap
import types
from pathlib import Path

import pytest
from PyQt6.QtCore import QEventLoop, QSettings, QTimer

from config import instance_lock, paths
from ui.watchlist_panel import GREEN, WatchlistPanel

REPO_ROOT = Path(__file__).resolve().parent.parent

#: S-P33-16: the classification depends on the staleness rule this pins.
_LOCK_MODULE_SOURCE = Path(instance_lock.__file__).read_text(encoding="utf-8")


# --------------------------------------------------------------------------
# Shared helpers
# --------------------------------------------------------------------------


class _Dialogs:
    """Records every dialog ``main()`` shows."""

    def __init__(self):
        self.calls = []

    def critical(self, parent, title, text):
        self.calls.append(("critical", title, text))
        return 0

    def warning(self, parent, title, text):
        self.calls.append(("warning", title, text))
        return 0

    def criticals(self):
        return [call for call in self.calls if call[0] == "critical"]


class _FakeApp:
    """A QApplication stand-in: no event loop, no widgets."""

    def setStyle(self, *_args):
        return None

    def setStyleSheet(self, *_args):
        return None

    def exec(self):
        return 0


class _FakeWindow:
    def __init__(self):
        self.shown = False

    def show(self):
        self.shown = True


def _child_env(db_path: Path) -> dict[str, str]:
    """A hermetic child environment: its own DB, offscreen Qt, live port."""
    env = dict(os.environ)
    env["DB_PATH"] = str(db_path)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["IBKR_PORT"] = "7496"
    env["IBKR_CLIENT_ID"] = "1"
    env.pop("PYTEST_CURRENT_TEST", None)
    return env


def _write_child(tmp_path: Path, name: str, source: str) -> Path:
    folder = tmp_path / "child"
    folder.mkdir(exist_ok=True)
    script = folder / name
    script.write_text(source)
    return script


# --------------------------------------------------------------------------
# P33-T14-01 — AC-D125.1: a missing, creatable DB directory is created
# --------------------------------------------------------------------------


def test_p33_t14_01_missing_db_directory_is_created_before_the_lock(tmp_path):
    db_path = tmp_path / "new" / "nested" / "x.sqlite3"
    assert not db_path.parent.exists()

    lock, message = instance_lock.acquire(db_path)
    assert lock is not None, message
    assert message == ""
    lock_path = instance_lock.lock_path_for(db_path)
    try:
        assert db_path.parent.is_dir(), "acquire did not create the DB directory"
        assert lock_path == db_path.parent / "x.sqlite3.lock"
        assert lock_path.exists(), "the lock file did not land beside the database"
    finally:
        lock.unlock()
    assert not lock_path.exists(), "unlock left the lock file behind"


# --------------------------------------------------------------------------
# P33-T14-02 — AC-D125.2: contention names the holder; a filesystem failure
#                names the path and the error and claims no instance
# --------------------------------------------------------------------------


def test_p33_t14_02_contention_names_the_holder(tmp_path):
    db_path = tmp_path / "held.sqlite3"
    held, message = instance_lock.acquire(db_path)
    assert held is not None, message
    try:
        second, refusal = instance_lock.acquire(db_path)
    finally:
        held.unlock()

    assert second is None
    assert "already running" in refusal
    assert str(os.getpid()) in refusal, refusal
    assert "could not create its instance lock" not in refusal, refusal


def test_p33_t14_02_read_only_directory_names_the_lock_and_the_error(tmp_path):
    if not hasattr(os, "geteuid") or os.geteuid() == 0:
        pytest.skip("needs POSIX directory permissions and a non-root user")

    read_only = tmp_path / "read_only"
    read_only.mkdir()
    read_only.chmod(0o500)
    db_path = read_only / "unwritable.sqlite3"
    lock_path = instance_lock.lock_path_for(db_path)
    try:
        lock, refusal = instance_lock.acquire(db_path)
    finally:
        read_only.chmod(0o700)

    assert lock is None
    assert str(lock_path) in refusal, refusal
    assert "permission denied" in refusal.lower(), refusal
    # AC-D125.2: a filesystem failure never claims another instance.
    assert "already running" not in refusal, refusal
    assert "another instance" not in refusal.lower(), refusal
    # AC-D125.3: and never advises DB_PATH.
    assert "DB_PATH" not in refusal, refusal


# --------------------------------------------------------------------------
# P33-T14-03 — AC-D125.3: the DB_PATH remedy belongs to contention only
# --------------------------------------------------------------------------


def test_p33_t14_03_db_path_advice_appears_only_in_the_contention_message(
    tmp_path,
):
    from PyQt6.QtCore import QLockFile

    db_path = tmp_path / "advice.sqlite3"
    held, _message = instance_lock.acquire(db_path)
    assert held is not None
    try:
        _, contention = instance_lock.acquire(db_path)
    finally:
        held.unlock()

    lock_path = instance_lock.lock_path_for(tmp_path / "elsewhere.sqlite3")
    filesystem_enum = instance_lock._filesystem_message(
        lock_path, QLockFile.LockError.PermissionError)
    filesystem_oserror = instance_lock._filesystem_message(
        lock_path, OSError(13, "Permission denied", str(lock_path)))

    assert "DB_PATH" in contention
    for message in (filesystem_enum, filesystem_oserror):
        assert "DB_PATH" not in message, message
        assert str(lock_path) in message, message


# --------------------------------------------------------------------------
# P33-T14-04 — AC-D125.4: SIGKILL leaves a stale lock that PID liveness breaks
# --------------------------------------------------------------------------

_HOLDER_SOURCE = """\
import sys

sys.path.insert(0, sys.argv[1])

from pathlib import Path

from config import instance_lock

lock, message = instance_lock.acquire(Path(sys.argv[2]))
if lock is None:
    print("REFUSED " + message, flush=True)
    sys.exit(2)
print("HELD", flush=True)
sys.stdin.readline()
lock.unlock()
"""


def test_p33_t14_04_sigkill_holder_is_broken_by_pid_liveness(tmp_path):
    db_path = tmp_path / "sigkilled.sqlite3"
    script = _write_child(tmp_path, "p33_holder.py", _HOLDER_SOURCE)
    proc = subprocess.Popen(
        [sys.executable, str(script), str(REPO_ROOT), str(db_path)],
        cwd=str(REPO_ROOT),
        env=_child_env(db_path),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        ready, _, _ = select.select([proc.stdout], [], [], 30)
        assert ready, "lock holder did not report readiness"
        line = proc.stdout.readline().strip()
        assert line == "HELD", f"{line!r} {proc.stderr.read()}"
        proc.kill()  # SIGKILL: no cleanup, the lock file stays behind
        proc.wait(timeout=30)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=30)

    lock_path = instance_lock.lock_path_for(db_path)
    assert lock_path.exists(), "SIGKILL should leave the lock file behind"

    lock, message = instance_lock.acquire(db_path)
    try:
        assert lock is not None, message
        assert message == ""
    finally:
        if lock is not None:
            lock.unlock()

    # The staleness rule that makes this work is unchanged.
    assert "lock.setStaleLockTime(0)" in _LOCK_MODULE_SOURCE


# --------------------------------------------------------------------------
# P33-T14-05 / -07 — AC-D127.1/.3: a garbage DB is one dialog, a non-zero
#                    exit, no window, and no mutation of the file
# --------------------------------------------------------------------------

_GARBAGE_SOURCE = """\
import json
import sys

sys.path.insert(0, sys.argv[1])

from config import paths
import main as entry

calls = []


class _Dialogs:
    @staticmethod
    def critical(parent, title, text):
        calls.append(["critical", title, text])
        return 0

    @staticmethod
    def warning(parent, title, text):
        calls.append(["warning", title, text])
        return 0


entry.QMessageBox = _Dialogs
code = entry.main()
print(json.dumps({
    "rc": code,
    "dialogs": calls,
    "db_path": str(paths.get_db_path()),
    "db_exists": __import__("pathlib").Path(paths.get_db_path()).exists(),
    "db_imported": "data.db" in sys.modules,
    "window_imported": "ui.main_window" in sys.modules,
}))
"""


def _run_garbage_start(tmp_path: Path):
    db_dir = tmp_path / "garbage_db"
    db_dir.mkdir()
    db_path = db_dir / "garbage.sqlite3"
    db_path.write_bytes(b"not a sqlite database at all\n" * 300)
    stat_before = db_path.stat()
    before = (
        hashlib.sha256(db_path.read_bytes()).hexdigest(),
        stat_before.st_ino,
        stat_before.st_size,
    )
    script = _write_child(tmp_path, "p33_garbage.py", _GARBAGE_SOURCE)
    proc = subprocess.run(
        [sys.executable, str(script), str(REPO_ROOT)],
        cwd=str(REPO_ROOT),
        env=_child_env(db_path),
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    return db_path, db_dir, before, payload


def test_p33_t14_05_garbage_database_is_one_critical_dialog(tmp_path):
    db_path, _db_dir, _before, payload = _run_garbage_start(tmp_path)

    assert payload["rc"] != 0
    assert payload["dialogs"], payload
    criticals = [call for call in payload["dialogs"] if call[0] == "critical"]
    assert len(criticals) == 1, payload["dialogs"]
    _kind, title, text = criticals[0]
    assert title == "NDThinkChart — cannot start"
    assert str(db_path) in text, text
    assert "not a database" in text, text
    # AC-D127.4: the window was never imported, let alone built.
    assert payload["window_imported"] is False, payload


def test_p33_t14_07_failed_start_does_not_mutate_the_database_file(tmp_path):
    db_path, db_dir, before, payload = _run_garbage_start(tmp_path)

    assert payload["rc"] != 0
    assert payload["db_exists"] is True
    # Byte-identical, same inode, same size: never deleted, recreated or moved.
    stat_after = db_path.stat()
    assert (
        hashlib.sha256(db_path.read_bytes()).hexdigest(),
        stat_after.st_ino,
        stat_after.st_size,
    ) == before
    # Nothing was created beside it: no journal, no lock, no backup copy.
    assert sorted(path.name for path in db_dir.iterdir()) == [db_path.name]


# --------------------------------------------------------------------------
# P33-T14-06 — AC-D127.2: the app-support mkdir is deferred to the guarded path
# --------------------------------------------------------------------------

_IMPORT_PATHS_SOURCE = """\
import config.paths as paths

print(paths.get_user_data_path())
"""


def test_p33_t14_06_importing_paths_does_not_mkdir(tmp_path):
    read_only_home = tmp_path / "read_only_home"
    read_only_home.mkdir()
    read_only_home.chmod(0o500)
    env = _child_env(tmp_path / "deferred" / "x.sqlite3")
    env["HOME"] = str(read_only_home)
    try:
        proc = subprocess.run(
            [sys.executable, "-c", _IMPORT_PATHS_SOURCE],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
        )
    finally:
        read_only_home.chmod(0o700)

    # An import-time mkdir would have raised on this unwritable HOME.
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == str(
        read_only_home / "Library" / "Application Support" / "NDThinkChart"
    ), proc.stdout
    assert not (
        read_only_home / "Library" / "Application Support" / "NDThinkChart"
    ).exists()


def test_p33_t14_06_unwritable_app_support_reaches_the_dialog(
    monkeypatch, tmp_path
):
    import main as entry

    db_path = tmp_path / "starts.sqlite3"

    def _deny():
        raise OSError("app support directory is not writable")

    monkeypatch.setattr(paths, "get_db_path", lambda: db_path)
    monkeypatch.setattr(paths, "ensure_user_data_dir", _deny)
    monkeypatch.setattr(entry, "QApplication", lambda *a, **k: _FakeApp())
    monkeypatch.setattr(entry.settings, "check_live_port", lambda: None)
    dialogs = _Dialogs()
    monkeypatch.setattr(entry, "QMessageBox", dialogs)

    assert entry.main() == 1

    criticals = dialogs.criticals()
    assert len(criticals) == 1, dialogs.calls
    _kind, title, text = criticals[0]
    assert title == "NDThinkChart — cannot start"
    assert str(db_path) in text, text
    assert "app support directory is not writable" in text, text
    assert not instance_lock.lock_path_for(db_path).exists()


# --------------------------------------------------------------------------
# P33-T14-08 — AC-D127.4: no window on a DB failure, and the lock is released
# --------------------------------------------------------------------------


def test_p33_t14_08_db_failure_builds_no_window_and_releases_the_lock(
    monkeypatch, tmp_path
):
    import data
    import main as entry

    db_path = tmp_path / "broken.sqlite3"
    monkeypatch.setattr(paths, "get_db_path", lambda: db_path)
    monkeypatch.setattr(paths, "ensure_user_data_dir", lambda: None)

    constructed = []

    class _SpyWindow:
        def __init__(self):
            constructed.append(self)

        def show(self):
            raise AssertionError("a failed start must not show a window")

    fake_window_module = types.ModuleType("ui.main_window")
    fake_window_module.MainWindow = _SpyWindow
    monkeypatch.setitem(sys.modules, "ui.main_window", fake_window_module)

    def _db_open_fails():
        raise sqlite3.DatabaseError("file is not a database")

    fake_db_module = types.ModuleType("data.db")
    fake_db_module.startup_notices = _db_open_fails
    monkeypatch.setitem(sys.modules, "data.db", fake_db_module)
    monkeypatch.setattr(data, "db", fake_db_module, raising=False)

    monkeypatch.setattr(entry, "QApplication", lambda *a, **k: _FakeApp())
    monkeypatch.setattr(entry.settings, "check_live_port", lambda: None)
    dialogs = _Dialogs()
    monkeypatch.setattr(entry, "QMessageBox", dialogs)

    assert entry.main() == 1

    assert constructed == [], "MainWindow was constructed on a failed DB open"
    criticals = dialogs.criticals()
    assert len(criticals) == 1, dialogs.calls
    _kind, title, text = criticals[0]
    assert title == "NDThinkChart — cannot start"
    assert str(db_path) in text, text
    assert "file is not a database" in text, text

    # `finally` unlocked: the file is gone and this process can take it again.
    assert not instance_lock.lock_path_for(db_path).exists()
    again, message = instance_lock.acquire(db_path)
    try:
        assert again is not None, message
        assert message == ""
    finally:
        if again is not None:
            again.unlock()


def test_p33_t14_08_lock_acquisition_stays_outside_the_guarded_try():
    import main as entry

    source = textwrap.dedent(inspect.getsource(entry.main))
    func = ast.parse(source).body[0]
    nodes = list(ast.walk(func))

    acquire_calls = [
        node
        for node in nodes
        if isinstance(node, ast.Call)
        and ast.unparse(node.func) == "instance_lock.acquire"
    ]
    assert len(acquire_calls) == 1
    acquire_call = acquire_calls[0]

    guarded = [
        node
        for node in nodes
        if isinstance(node, ast.Try)
        and any(
            handler.type is not None
            and "sqlite3.Error" in ast.unparse(handler.type)
            for handler in node.handlers
        )
    ]
    assert len(guarded) == 1, "expected exactly one guarded startup block"
    guarded_try = guarded[0]

    # The acquisition is not inside the try body at all ...
    assert not any(
        node is acquire_call
        for statement in guarded_try.body
        for node in ast.walk(statement)
    ), "instance_lock.acquire must not be swallowed by the guarded try"
    # ... it runs first, and its refusal returns through the existing path ...
    assert acquire_call.lineno < guarded_try.lineno
    # ... and `finally` still unlocks the lock this block took.
    finally_source = ast.unparse(
        ast.Module(body=guarded_try.finalbody, type_ignores=[])
    )
    assert "lock.unlock()" in finally_source, finally_source


# --------------------------------------------------------------------------
# P33-T13 — D123: one reused flash timer per watchlist cell
# --------------------------------------------------------------------------

DEFAULT_BG = "#101218"


class _FakeMdManager:
    """Minimal MarketDataManager double: hands out unique reqIds."""

    def __init__(self):
        self._next = 1

    def req_mkt_data(self, contract):
        req_id = self._next
        self._next += 1
        return req_id

    def cancel_mkt_data(self, req_id):
        return None


def _flash_panel(tmp_path: Path, name: str = "p33_t13.ini") -> WatchlistPanel:
    settings = QSettings(str(tmp_path / name), QSettings.Format.IniFormat)
    settings.clear()
    settings.sync()
    panel = WatchlistPanel(settings=settings)
    panel.set_market_data_manager(_FakeMdManager())
    return panel


def _spin(qapp, ms: int) -> None:
    """Process the event loop for ``ms`` real milliseconds."""
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _bg(panel: WatchlistPanel, row: int, key: str) -> str:
    item = panel._item(row, key)
    assert item is not None, f"no cell item at ({row}, {key!r})"
    return item.background().color().name()


def test_p33_t13_01_twenty_flashes_reuse_one_timer(tmp_path, qapp):
    panel = _flash_panel(tmp_path)
    try:
        panel.add_symbol("AAPL", object())
        for _ in range(20):
            panel._flash(0, "last", GREEN)

        # AC-D123.1: one child QTimer for the one cell touched, never 20.
        assert len(panel.findChildren(QTimer)) == 1
        assert len(panel._flash_timers) == 1
        assert (0, "last") in panel._flash_timers
    finally:
        panel.close()


def test_p33_t13_02_flash_reverts_and_restarts_the_same_timer(tmp_path, qapp):
    panel = _flash_panel(tmp_path, "p33_t13_identity.ini")
    try:
        panel.add_symbol("AAPL", object())

        panel._flash(0, "last", GREEN)
        first = panel._flash_timers[(0, "last")]
        assert _bg(panel, 0, "last") == GREEN.name()

        # AC-D123.2: a second flash restarts the same QTimer instance.
        panel._flash(0, "last", GREEN)
        assert panel._flash_timers[(0, "last")] is first

        _spin(qapp, 600)  # past the 400 ms flash window
        assert _bg(panel, 0, "last") == DEFAULT_BG
    finally:
        panel.close()


def test_p33_t13_03_row_removal_leaves_only_live_cell_keys(tmp_path, qapp):
    panel = _flash_panel(tmp_path, "p33_t13_removal.ini")
    try:
        for symbol in ("AAPL", "MSFT", "TSLA"):
            panel.add_symbol(symbol, object())
        for row in range(3):
            panel._flash(row, "last", GREEN)

        removed = panel._flash_timers[(1, "last")]
        assert panel.remove_symbol("MSFT") is True
        # A column-layout rebuild after the removal, as the defect describes.
        panel._apply_columns()

        assert panel.table.rowCount() == 2
        assert removed not in panel._flash_timers.values()
        assert not removed.isActive(), "the removed row's timer is still armed"
        # AC-D123.3: no key outside the current rows x keys survives.
        live_keys = {(r, "last") for r in range(panel.table.rowCount())}
        assert set(panel._flash_timers) <= live_keys
        assert len(panel._flash_timers) == 2

        # Let every surviving timer fire; none may raise or touch a dead row.
        recorded = []
        prev_hook = sys.excepthook

        def _record(exc_type, exc, tb):
            recorded.append((exc_type, exc))

        sys.excepthook = _record
        try:
            _spin(qapp, 600)
        finally:
            sys.excepthook = prev_hook

        assert recorded == [], recorded
        assert panel.table.rowCount() == 2
        assert _bg(panel, 0, "last") == DEFAULT_BG
    finally:
        panel.close()
