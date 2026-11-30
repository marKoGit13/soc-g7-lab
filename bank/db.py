import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

DATABASE_PATH = Path("/data/soc.sqlite3")
SCHEMA_PATH = Path(__file__).with_name("schema.sql")


_database_override = ContextVar("demo_database", default=None)


@contextmanager
def database_scope(path):
    token = _database_override.set(path)
    try:
        yield
    finally:
        _database_override.reset(token)


def current_database_path():
    return _database_override.get() or DATABASE_PATH


def connect():
    db = sqlite3.connect(current_database_path(), timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db
