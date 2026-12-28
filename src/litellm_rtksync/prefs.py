"""Interface preferences persisted in SQLite.

Uses the synchronizer's own database, never the gateway's SQLite: writing our
tables into the gateway database would create schema coupling and a risk of
conflict with its migrations.

The path follows the same directory as the dashboard's other local credentials,
so the preference survives a browser change, a private window and a cache
clear — unlike localStorage.
"""

import os
import sqlite3
import stat
import threading
from typing import Dict, Optional

PREFS_FILE_NAME = "ui_prefs.sqlite"
_lock = threading.Lock()


def resolve_prefs_path(base_dir: str) -> str:
    """Path of the preferences database inside the given directory."""
    return os.path.join(base_dir or ".", PREFS_FILE_NAME)


def _restrict_to_owner(path: str) -> None:
    """The database holds the dashboard password hash: always readable by its owner only.

    Without this the file was created with whatever mode the process had (0644 in
    the container), next to the recovery credential, which is already 0600.
    """
    if not path or path == ":memory:" or path.startswith("file:"):
        return
    try:
        os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
        # `lstat`: through a symbolic link `chmod` would change the file it points to,
        # which is not ours.
        mode = os.lstat(path).st_mode
        if stat.S_ISREG(mode) and mode & 0o077:
            os.chmod(path, 0o600)
    except OSError:
        # With no permission to create or adjust, the connect just below is what
        # answers, with the error the caller already knows how to handle.
        pass


def _connect(path: str) -> sqlite3.Connection:
    _restrict_to_owner(path)
    conn = sqlite3.connect(path, timeout=10.0)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS ui_preferences ("
        "  key TEXT PRIMARY KEY,"
        "  value TEXT NOT NULL,"
        "  updated_at TEXT NOT NULL DEFAULT (datetime('now'))"
        ")"
    )
    return conn


def get_preference(path: str, key: str, default: Optional[str] = None) -> Optional[str]:
    """Reads a preference. Returns the default when the database does not exist or fails."""
    if not path:
        return default
    try:
        with _lock:
            conn = _connect(path)
            try:
                row = conn.execute(
                    "SELECT value FROM ui_preferences WHERE key = ?", (key,)
                ).fetchone()
            finally:
                conn.close()
        return row[0] if row else default
    except sqlite3.Error:
        return default


def set_preference(path: str, key: str, value: str) -> bool:
    """Writes a preference. Returns False when the disk does not allow writing."""
    return set_preferences(path, {key: value})


def set_preferences(path: str, values: Dict[str, str]) -> bool:
    """Writes preferences that belong together in one transaction: all of them or none."""
    if not path:
        return False
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with _lock:
            conn = _connect(path)
            try:
                with conn:
                    conn.executemany(
                        "INSERT INTO ui_preferences (key, value, updated_at) "
                        "VALUES (?, ?, datetime('now')) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                        "updated_at = excluded.updated_at",
                        [(key, str(value)) for key, value in values.items()],
                    )
            finally:
                conn.close()
        return True
    except (sqlite3.Error, OSError):
        return False
