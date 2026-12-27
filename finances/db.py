"""The single SQLite file that holds everything."""

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY,
    account TEXT NOT NULL,
    account_name TEXT NOT NULL,
    booking_date TEXT NOT NULL,
    cents INTEGER NOT NULL CHECK (cents >= 0),
    direction TEXT NOT NULL CHECK (direction IN ('DBIT', 'CRDT')),
    description TEXT NOT NULL,
    reference TEXT
);
CREATE INDEX IF NOT EXISTS transactions_by_date ON transactions (booking_date);
CREATE TABLE IF NOT EXISTS corrections (
    merchant TEXT PRIMARY KEY,
    category TEXT NOT NULL
);
"""


def connect(path: str | Path) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Each web request opens its own connection, but may use it from two threads.
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn
