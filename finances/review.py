"""Payments whose category deserves a look, and why. This only warns: it changes nothing."""

import sqlite3

from finances.categories import NOT_SPENT, UNCATEGORIZED, normalize
from finances.summary import MonthTransaction

REFUND_WORDS = ("DEVOLUCION", "REFUND", "REEMBOLSO")
DAYS_BETWEEN_ACCOUNTS = 3


def to_review(
    conn: sqlite3.Connection, month: str, transactions: list[MonthTransaction]
) -> dict[int, list[str]]:
    """The reasons for each payment of a month, written as YYYY-MM, by its id."""
    maybe_transfers = _maybe_transfers(conn, month)
    reasons = {t.id: _reasons(t, t.may_be_transfer or t.id in maybe_transfers) for t in transactions}
    return {id: found for id, found in reasons.items() if found}


def _reasons(t: MonthTransaction, maybe_transfer: bool) -> list[str]:
    if t.pays_back or t.is_waiting:
        return []  # the user has said what it is, or it is in the list of Bizums
    name, kind = t.category.name, t.category.kind
    reasons = []
    if kind == UNCATEGORIZED:
        reasons.append("Aún sin categoría")
    if t.is_chosen:
        return reasons  # the user has already decided the rest
    if kind == "expense" and t.signed_cents > 0 and not _says_refund(f"{t.description} {t.payment_text}"):
        reasons.append(f"Es dinero que entra, pero «{name}» es de gastos")
    if kind == "income" and t.signed_cents < 0:
        reasons.append(f"Es dinero que sale, pero «{name}» es de ingresos")
    if kind not in NOT_SPENT and maybe_transfer:
        reasons.append("Quizá sea un traspaso entre tus cuentas")
    return reasons


def _says_refund(text: str) -> bool:
    return any(word.startswith(REFUND_WORDS) for word in normalize(text).split())


def _maybe_transfers(conn: sqlite3.Connection, month: str) -> set[int]:
    """Payments with an opposite one of the same amount, in another account, days apart.

    The other one may be in another month, or already marked as not counted: then this one
    is the half that is still missing.
    """
    rows = conn.execute(
        """SELECT id FROM transactions AS t
           WHERE substr(booking_date, 1, 7) = :month AND cents > 0 AND EXISTS (
               SELECT 1 FROM transactions AS other
               WHERE other.booking_date BETWEEN date(t.booking_date, :before)
                                            AND date(t.booking_date, :after)
                 AND other.cents = t.cents
                 AND other.direction <> t.direction
                 AND other.account <> t.account
                 AND other.pays_back IS NULL)""",
        {
            "month": month,
            "before": f"-{DAYS_BETWEEN_ACCOUNTS} days",
            "after": f"+{DAYS_BETWEEN_ACCOUNTS} days",
        },
    )
    return {row["id"] for row in rows}
