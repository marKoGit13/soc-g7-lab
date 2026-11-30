import sqlite3
from pathlib import Path

DATABASE_PATH = Path("/data/soc.sqlite3")
SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def connect():
    db = sqlite3.connect(DATABASE_PATH, timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db
