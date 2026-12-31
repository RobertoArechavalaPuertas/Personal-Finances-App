"""What waits for the user: new payments, to confirm their category, and Bizums, to say what they are."""

import sqlite3
from collections.abc import Callable
from datetime import date, timedelta

from finances.categories import UNCATEGORIZED, Categorizer, is_bizum
from finances.importers import Transaction
from finances.summary import MonthTransaction, read_transactions

# An older payment that appears now is history the bank did not give before.
DAYS_BACK = timedelta(days=14)


def is_news(conn: sqlite3.Connection, account: str) -> Callable[[Transaction], bool]:
    """Tell which payments of an account deserve the user's attention when they arrive.

    Not the history of the first load, nor a merchant whose category the user already chose,
    nor a Bizum, which has its own list.
    """
    latest = conn.execute(
        "SELECT max(booking_date) FROM transactions WHERE account = ?", (account,)
    ).fetchone()[0]
    if latest is None:
        return lambda txn: False
    since = str(date.fromisoformat(latest) - DAYS_BACK)
    categorizer = Categorizer(conn)
    return lambda txn: txn.booking_date >= since and not (
        is_bizum(txn.description, txn.payment_text) or categorizer.is_chosen(txn.description, None)
    )


def count(conn: sqlite3.Connection) -> int:
    return len(new_payments(conn))


def new_payments(conn: sqlite3.Connection) -> list[MonthTransaction]:
    """Of any month, newest first. Bizums are apart."""
    return [t for t in read_transactions(conn, "is_new = 1") if not t.is_waiting]


def bizums(conn: sqlite3.Connection) -> list[MonthTransaction]:
    """The Bizums left out of the totals until the user reviews them, of any month, newest first."""
    # What is linked waits only for its expense, which is in the list.
    return [t for t in read_transactions(conn, "category_id IS NULL OR category_id IN"
            " (SELECT id FROM categories WHERE kind = 'uncategorized')") if t.is_waiting and not t.pays_back]


def confirm(conn: sqlite3.Connection, up_to: int) -> None:
    """Accept the suggested categories up to a payment's id: later ones were not on screen."""
    accepted = [
        (t.id,) for t in new_payments(conn) if t.id <= up_to and t.category.kind != UNCATEGORIZED
    ]
    with conn:
        conn.executemany("UPDATE transactions SET is_new = 0 WHERE id = ?", accepted)
