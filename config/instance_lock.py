"""config/instance_lock.py — one process owns the user-space database (D95).

The guard is about **database ownership** (A240), not window management: the
lock file is derived from the resolved database path, so it sits beside the
database it protects and is named after it. ``config.paths.get_db_path()``
honours ``DB_PATH``, so an override resolves to a different file -- and
therefore to a different lock -- by construction; two differently configured
instances never contend.

``QLockFile`` records the holder's pid and hostname. ``setStaleLockTime(0)``
makes staleness a matter of process liveness (POSIX ``kill(pid, 0)``) rather
than a 30-second timer, so a crashed instance cannot block a restart: the
next start breaks its lock immediately.

A failed acquisition is classified through ``QLockFile.error()``. Only
``LockFailedError`` means another live process holds the database; a
``PermissionError`` or ``UnknownError`` is a filesystem failure, and the two
cases get different messages because the remedies differ (D125). The lock's
parent directory is created before the attempt, so a ``DB_PATH`` override
naming a directory that does not exist yet can start instead of being told
another instance is running.

The lock is taken by the entry point (``main.main``) before anything imports
the database. It must never be acquired in ``MainWindow.__init__`` or
``data/db.py`` -- hundreds of tests construct one of those and none of them is
a second database owner.
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QLockFile, QSysInfo

LOCK_SUFFIX = ".lock"
_APP_NAME = "NDThinkChart"

#: Human-readable detail for a non-contention ``QLockFile`` error.
_LOCK_ERROR_DETAIL = {
    QLockFile.LockError.PermissionError: "permission denied",
    QLockFile.LockError.UnknownError: "unknown error",
}


def lock_path_for(db_path: Path) -> Path:
    """Return the lock file that guards ``db_path``: ``<parent>/<name>.lock``."""
    db_path = Path(db_path)
    return db_path.parent / (db_path.name + LOCK_SUFFIX)


def acquire(db_path: Path) -> tuple[object | None, str]:
    """Take the database-ownership lock for the resolved ``db_path``.

    Returns ``(lock, "")`` when this process now owns the database, or
    ``(None, message)`` when the lock cannot be taken. The lock's parent
    directory is created first — the lock sits beside the database and a
    ``DB_PATH`` override may name a directory that does not exist yet, so a
    failure there is reported as the filesystem problem it is.

    A failed ``tryLock(0)`` is classified through ``QLockFile.error()``:
    ``LockFailedError`` means another live process holds the lock, and the
    message names it (pid and host) together with the ``DB_PATH`` remedy.
    Anything else (``PermissionError``, ``UnknownError``) is a filesystem
    failure: the message names the lock path and the error and never claims
    another instance. The returned lock must be ``unlock()``ed by the caller.
    """
    lock_path = lock_path_for(db_path)
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return None, _filesystem_message(lock_path, exc)

    lock = QLockFile(str(lock_path))
    # PID liveness, not a 30 s timer: a crash must not block a restart.
    lock.setStaleLockTime(0)
    if lock.tryLock(0):
        return lock, ""
    error = lock.error()
    if error == QLockFile.LockError.LockFailedError:
        return None, _refusal_message(lock)
    return None, _filesystem_message(lock_path, error)


def _filesystem_message(lock_path: Path, error: object) -> str:
    """The refusal text for a failure that is not another instance (D125.3).

    Names the lock path and the error, states that nothing was opened, and
    offers no ``DB_PATH`` advice: a different path does not fix permissions.
    """
    detail = _LOCK_ERROR_DETAIL.get(error, str(error))
    return (
        f"{_APP_NAME} could not create its instance lock file at {lock_path}: "
        f"{detail}. The database was not opened; check that the directory "
        "exists and is writable."
    )


def _refusal_message(lock: QLockFile) -> str:
    """The refusal text: who is running, and how to run side by side."""
    ok, pid, hostname, _appname = lock.getLockInfo()
    if ok and pid > 0:
        where = (
            "on this machine"
            if not hostname or hostname == QSysInfo.machineHostName()
            else f"on {hostname}"
        )
        return (
            f"{_APP_NAME} is already running (process {pid} {where}). "
            "Close it to continue, or set DB_PATH to run against a different "
            "database."
        )
    return (
        f"{_APP_NAME} is already running. Close the other instance to "
        "continue, or set DB_PATH to run against a different database."
    )
