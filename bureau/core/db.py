"""SQLite connection helpers for the service."""

import asyncio
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from threading import local
from types import SimpleNamespace

BUSY_TIMEOUT_MS = 5000


def connect_db(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=BUSY_TIMEOUT_MS / 1000)
    db.row_factory = sqlite3.Row
    db.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    return db


def _contains_connection_or_cursor(value, seen=None):
    if isinstance(value, (sqlite3.Connection, sqlite3.Cursor)):
        return True
    if not isinstance(value, (dict, list, tuple, set, frozenset)):
        return False
    seen = set() if seen is None else seen
    if id(value) in seen:
        return False
    seen.add(id(value))
    values = (*value.keys(), *value.values()) if isinstance(value, dict) else value
    return any(_contains_connection_or_cursor(item, seen) for item in values)


async def run_async(path: Path, operation):
    """Run a complete SQLite unit on a worker that owns the connection."""

    def execute():
        with closing(connect_db(path)) as db:
            try:
                result = operation(db)
                if _contains_connection_or_cursor(result):
                    raise TypeError("SQLite operation cannot return connections or cursors")
                db.commit()
                return result
            except BaseException:
                db.rollback()
                raise

    return await asyncio.to_thread(execute)


def initialize_journal(path: Path) -> None:
    with closing(connect_db(path)) as db:
        db.execute("PRAGMA journal_mode = WAL")


def get_db(path: Path, state) -> sqlite3.Connection:
    db = getattr(state, "_db", None)
    if db is None:
        db = connect_db(path)
        state._db = db
    return db


def close_db(state) -> None:
    db = getattr(state, "_db", None)
    if db is not None:
        del state._db
        db.close()


class DatabaseScope:
    """Synchronous connection owned by the thread executing the operation."""

    def __init__(self, path: Path):
        self.path = path
        self._local = local()

    def active(self):
        return hasattr(self._local, "state")

    def connection(self):
        return get_db(self.path, self._local.state)

    @contextmanager
    def open(self):
        previous = getattr(self._local, "state", None)
        state = self._local.state = SimpleNamespace()
        try:
            yield
        finally:
            try:
                close_db(state)
            finally:
                if previous is None:
                    del self._local.state
                else:
                    self._local.state = previous
