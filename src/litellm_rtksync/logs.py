"""Persistent log file with daily rotation and age-based purge.

A container's stdout/stderr is volatile: it is gone on `docker rm`, gets
truncated by the log driver and does not survive a restart. The events that
matter for auditing (token refresh, sync failure, dashboard access) are also
written to a file, with daily rotation and configurable retention.

Environment variables:
    LOG_DIR             Directory of the log files. Default: <DB dir>/logs,
                        falling back to ~/.<product slug>/logs.
    LOG_RETENTION_DAYS  Days kept before the purge. Default: 30.
    LOG_LEVEL           Minimum level recorded (DEBUG/INFO/WARNING/ERROR). Default: INFO.
    LOG_TO_STDOUT       Mirrors to stdout (1=yes, 0=no). Default: 1.
"""

import logging
import os
import re
import sys
import threading
import time
from logging.handlers import TimedRotatingFileHandler
from typing import Optional

from .identity import PRODUCT_NAME

# The product slug in lowercase: it names the file, the logger and the fallback
# directory. It comes from the identity so the siblings, running on the same
# machine, never write to the same file.
SLUG = PRODUCT_NAME.lower()

LOG_FILE_NAME = f"{SLUG}.log"
# Left in the log folder by a release from 1.2.0 on when it starts the first log
# there: a log without it was written by a release up to 1.1.0.
NEW_INSTALL_MARKER = f".{SLUG}-new-install"
DEFAULT_RETENTION_DAYS = 30

_logger: Optional[logging.Logger] = None
_lock = threading.Lock()


def get_retention_days() -> int:
    """Configured retention days, with a floor of 1 day."""
    try:
        return max(1, int(os.environ.get("LOG_RETENTION_DAYS", str(DEFAULT_RETENTION_DAYS))))
    except (TypeError, ValueError):
        return DEFAULT_RETENTION_DAYS


def resolve_log_dir(db_path: str = "") -> str:
    """Resolves the log directory from the environment, the database or home."""
    configured = os.environ.get("LOG_DIR", "").strip()
    if configured:
        return configured

    if db_path:
        candidate = os.path.join(os.path.dirname(db_path), "logs")
        parent = os.path.dirname(candidate)
        if parent and os.path.isdir(parent) and os.access(parent, os.W_OK):
            return candidate

    return os.path.join(os.path.expanduser("~"), f".{SLUG}", "logs")


def _has_log(log_dir: str) -> bool:
    """Whether this service already wrote a log there, current or rotated."""
    try:
        return any(entry.startswith(LOG_FILE_NAME) for entry in os.listdir(log_dir))
    except OSError:
        return False


def earlier_release_log(db_path: str = "") -> str:
    """The log folder when a release up to 1.1.0 wrote in it, otherwise "".

    Takes the same argument as `setup_logging` and answers the same before and
    after it. It matters because those releases, with the recovery credential set
    in the environment and the dashboard never opened, wrote no other file.
    """
    log_dir = resolve_log_dir(db_path)
    marked = os.path.exists(os.path.join(log_dir, NEW_INSTALL_MARKER))
    return log_dir if _has_log(log_dir) and not marked else ""


def _mark_new_install(log_dir: str) -> None:
    """Call before the log file is opened, so that no log is ever left unmarked."""
    if _has_log(log_dir):
        return
    try:
        os.close(_open_owner_only(os.path.join(log_dir, NEW_INSTALL_MARKER), os.O_WRONLY | os.O_CREAT))
    except OSError:
        # The log matters more than the marker.
        pass


def purge_expired_logs(log_dir: str, retention_days: Optional[int] = None) -> int:
    """Removes rotated log files older than the retention. Returns how many it deleted."""
    if not os.path.isdir(log_dir):
        return 0

    days = get_retention_days() if retention_days is None else max(1, retention_days)
    cutoff = time.time() - (days * 86400)
    removed = 0

    for entry in os.listdir(log_dir):
        # Only touches this service's rotated files; the active file is preserved.
        if not entry.startswith(LOG_FILE_NAME) or entry == LOG_FILE_NAME:
            continue
        path = os.path.join(log_dir, entry)
        try:
            if os.path.isfile(path) and os.path.getmtime(path) < cutoff:
                os.remove(path)
                removed += 1
        except OSError:
            continue

    return removed


# What must not reach the line raw: `\r` and `\n`; the other characters a reader
# treats as end of line (VT, FF, FS, GS, RS, NEL, U+2028, U+2029); and the
# control characters a terminal uses to move the cursor up and rewrite the
# previous line (ESC, CSI). Tab stays.
_LINE_BREAKERS = re.compile("[\x00-\x08\x0a-\x1f\x7f-\x9f\u2028\u2029]")
_ESCAPES = {"\r": "\\r", "\n": "\\n"}


def _escape_match(match: "re.Match[str]") -> str:
    char = match.group(0)
    code = ord(char)
    return _ESCAPES.get(char) or ("\\x%02x" % code if code < 0x100 else "\\u%04x" % code)


class SingleLineFormatter(logging.Formatter):
    """A record takes one line, even when the text contains a line break.

    Connection names, model names and provider error messages come from outside.
    With a line break inside, the rest of the text became a new line of the file,
    with a date, level and tag chosen by whoever wrote the data.
    """

    def formatMessage(self, record: logging.LogRecord) -> str:
        record.message = _LINE_BREAKERS.sub(_escape_match, record.message)
        return super().formatMessage(record)


def _open_owner_only(path: str, flags: int) -> int:
    descriptor = os.open(path, flags, 0o600)
    # The file an earlier version left already exists, with its previous mode.
    if hasattr(os, "fchmod") and not os.path.islink(path):
        try:
            os.fchmod(descriptor, 0o600)
        except OSError:
            pass
    return descriptor


class _OwnerOnlyFile(TimedRotatingFileHandler):
    """The log tells who tried to sign in and from where: created owner-readable only."""

    def _open(self):
        return open(self.baseFilename, self.mode, encoding=self.encoding,
                    errors=self.errors, opener=_open_owner_only)


def setup_logging(db_path: str = "") -> logging.Logger:
    """Configures (only once) the logger with a rotating file and optional stdout mirror."""
    global _logger
    with _lock:
        if _logger is not None:
            return _logger

        logger = logging.getLogger(SLUG)
        logger.setLevel(getattr(logging, os.environ.get("LOG_LEVEL", "INFO").upper(), logging.INFO))
        logger.propagate = False
        logger.handlers.clear()

        formatter = SingleLineFormatter(
            "[%(asctime)s] [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
        )

        log_dir = resolve_log_dir(db_path)
        try:
            os.makedirs(log_dir, exist_ok=True)
            _mark_new_install(log_dir)
            # backupCount with daily rotation equals retention in days.
            file_handler = _OwnerOnlyFile(
                os.path.join(log_dir, LOG_FILE_NAME),
                when="midnight",
                interval=1,
                backupCount=get_retention_days(),
                encoding="utf-8",
                utc=True,
            )
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)
            purge_expired_logs(log_dir)
        except OSError as e:
            # Without write permission the service carries on: the log file is a bonus,
            # never a reason for the synchronizer not to start.
            print(f"[LOG] Log file unavailable in {log_dir}: {e}", file=sys.stderr, flush=True)

        if os.environ.get("LOG_TO_STDOUT", "1") not in ("0", "false", "no"):
            stream_handler = logging.StreamHandler(sys.stdout)
            stream_handler.setFormatter(formatter)
            logger.addHandler(stream_handler)

        _logger = logger
        return logger


def get_logger() -> logging.Logger:
    """Returns the configured logger, initializing it with the defaults if needed."""
    return _logger if _logger is not None else setup_logging()


def reset_logging() -> None:
    """Discards the current configuration. Exists to allow isolated tests."""
    global _logger
    with _lock:
        if _logger is not None:
            for handler in list(_logger.handlers):
                handler.close()
                _logger.removeHandler(handler)
        _logger = None
