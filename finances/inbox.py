"""New payments from the bank, waiting for the user to confirm or change their category."""

import sqlite3
from collections.abc import Callable
from datetime import date, timedelta

from finances.categories import UNCATEGORIZED, Categorizer
from finances.importers import Transaction
from finances.summary import MonthTransaction, as_shown

# An older payment that appears now is history the bank did not give before.
DAYS_BACK = timedelta(days=14)


def is_news(conn: sqlite3.Connection, account: str) -> Callable[[Transaction], bool]:
    """Tell which payments of an account deserve the user's attention when they arrive.

    Not the history of the first load, nor a merchant whose category the user already chose.
    """
    latest = conn.execute(
        "SELECT max(booking_date) FROM transactions WHERE account = ?", (account,)
    ).fetchone()[0]
    if latest is None:
        return lambda txn: False
    since = str(date.fromisoformat(latest) - DAYS_BACK)
    categorizer = Categorizer(conn)
    return lambda txn: txn.booking_date >= since and not categorizer.is_chosen(txn.description, None)


def count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT count(*) FROM transactions WHERE is_new = 1").fetchone()[0]


def new_payments(conn: sqlite3.Connection) -> list[MonthTransaction]:
    """Of any month, newest first."""
    categorizer = Categorizer(conn)
    rows = conn.execute(
        "SELECT * FROM transactions WHERE is_new = 1 ORDER BY booking_date DESC, id DESC"
    )
    return [as_shown(row, categorizer) for row in rows]


def confirm(conn: sqlite3.Connection, up_to: int) -> None:
    """Accept the suggested categories up to a payment's id: later ones were not on screen."""
    accepted = [
        (t.id,) for t in new_payments(conn) if t.id <= up_to and t.category.kind != UNCATEGORIZED
    ]
    with conn:
        conn.executemany("UPDATE transactions SET is_new = 0 WHERE id = ?", accepted)
