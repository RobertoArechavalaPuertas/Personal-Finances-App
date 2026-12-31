"""Shared expenses: money that came in and pays back something the user paid.

The app only keeps which expense a refund pays back, and only because the user said so.
`summary.py` does the rest: the refund takes the category of its expense.
"""

import sqlite3
from datetime import date, timedelta

from finances.categories import NOT_SPENT, PAYMENT_WORDS, normalize
from finances.money import money
from finances.summary import MonthTransaction, read_transactions

DAYS_BEFORE = timedelta(days=60)
DAYS_AFTER = timedelta(days=7)
DAYS_LIKELY = 7  # without a word in common, only an expense this near is worth suggesting
MAX_LIKELY = 3


class SharedError(ValueError):
    """The change is not possible; the message is shown to the user."""


def refund(conn: sqlite3.Connection, transaction_id: int) -> MonthTransaction:
    """A payment that can pay back an expense: only money that came in."""
    found = read_transactions(conn, "id = ? AND direction = 'CRDT'", (transaction_id,))
    if not found:
        raise SharedError("Solo se puede enlazar con un gasto el dinero que entra.")
    return found[0]


def expenses_near(
    conn: sqlite3.Connection, refund: MonthTransaction, older: bool = False
) -> tuple[list[MonthTransaction], str]:
    """The expenses it may pay back, newest first, and the first day that is near.

    From 60 days before to 7 days after, or everything before that too.
    """
    day = date.fromisoformat(refund.booking_date)
    first, last = str(day - DAYS_BEFORE), str(day + DAYS_AFTER)
    return read_transactions(
        conn, "direction = 'DBIT' AND booking_date BETWEEN ? AND ?", ("" if older else first, last)
    ), first


def likely(refund: MonthTransaction, expenses: list[MonthTransaction]) -> list[MonthTransaction]:
    """The few expenses it most probably pays back, best first. It only helps to choose.

    They have enough left, and share a word with it ("pádel") or are only days away. What was
    paid in full comes before a Bizum sent, which is usually the user's own part already.
    """
    said = _telling_words(refund)
    found = []
    for expense in expenses:
        days = abs((date.fromisoformat(refund.booking_date) - date.fromisoformat(expense.booking_date)).days)
        shared = len(said & _telling_words(expense))
        fits = left_for(expense, refund.id) >= refund.signed_cents and expense.category.kind not in NOT_SPENT
        if fits and (shared or days <= DAYS_LIKELY):
            found.append(((expense.is_bizum, -shared, days), expense))
    return [expense for _, expense in sorted(found, key=lambda pair: pair[0])[:MAX_LIKELY]]


def _telling_words(t: MonthTransaction) -> set[str]:
    words = normalize(f"{t.description} {t.payment_text}").split()
    return {word for word in words if len(word) > 2} - PAYMENT_WORDS


def has_older(conn: sqlite3.Connection, first: str) -> bool:
    return bool(conn.execute(
        "SELECT EXISTS (SELECT 1 FROM transactions WHERE direction = 'DBIT' AND booking_date < ?)", (first,)
    ).fetchone()[0])


def left_for(expense: MonthTransaction, refund_id: int) -> int:
    """What can still be paid back, without counting this refund if it is already linked."""
    return expense.share + sum(r.cents for r in expense.paid_back if r.id == refund_id)


def link(conn: sqlite3.Connection, refund_id: int, expense_id: int) -> None:
    """Say which expense a refund pays back. It replaces the one it had."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")  # two refunds at once must not exceed the expense
        paid = refund(conn, refund_id)
        found = read_transactions(conn, "id = ? AND direction = 'DBIT'", (expense_id,))
        if not found:
            raise SharedError("Elige un movimiento de dinero que sale.")
        left = left_for(found[0], refund_id)
        if paid.signed_cents > left:
            raise SharedError(
                f"{money(paid.signed_cents)} es más de lo que falta por devolver de ese gasto: {money(left)}."
            )
        conn.execute(
            "UPDATE transactions SET pays_back = ?, is_new = 0 WHERE id = ?", (expense_id, refund_id)
        )


def unlink(conn: sqlite3.Connection, refund_id: int) -> None:
    """The refund goes back to the category it had on its own."""
    with conn:
        conn.execute("UPDATE transactions SET pays_back = NULL WHERE id = ?", (refund_id,))
