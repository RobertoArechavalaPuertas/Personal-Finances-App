"""One month's income, expenses and totals by category. All amounts are cents."""

import sqlite3
from collections import Counter
from dataclasses import dataclass

from finances.categories import (
    INCOME_CATEGORIES, TRANSFERS, UNCATEGORIZED, categorize, load_corrections, merchant_of,
)


@dataclass(frozen=True)
class MonthTransaction:
    id: int
    booking_date: str
    account_name: str
    description: str
    signed_cents: int
    category: str
    can_correct: bool


@dataclass(frozen=True)
class MonthSummary:
    income_by_category: list[tuple[str, int]]
    expenses_by_category: list[tuple[str, int]]
    transactions: list[MonthTransaction]

    @property
    def income(self) -> int:
        return sum(cents for _, cents in self.income_by_category)

    @property
    def expenses(self) -> int:
        return sum(cents for _, cents in self.expenses_by_category)

    @property
    def balance(self) -> int:
        return self.income - self.expenses


def month_summary(conn: sqlite3.Connection, month: str) -> MonthSummary:
    """Summarize a month written as YYYY-MM."""
    corrections = load_corrections(conn)
    rows = conn.execute(
        "SELECT * FROM transactions WHERE substr(booking_date, 1, 7) = ?"
        " ORDER BY booking_date DESC, id DESC",
        (month,),
    )
    income, expenses, transactions = Counter(), Counter(), []
    for row in rows:
        signed = row["cents"] if row["direction"] == "CRDT" else -row["cents"]
        category = categorize(row["description"], corrections)
        if category in INCOME_CATEGORIES or (category == UNCATEGORIZED and signed > 0):
            income[category] += signed
        elif category != TRANSFERS:
            expenses[category] -= signed  # so a refund lowers its category
        transactions.append(MonthTransaction(
            row["id"], row["booking_date"], row["account_name"], row["description"],
            signed, category, bool(merchant_of(row["description"])),
        ))
    return MonthSummary(income.most_common(), expenses.most_common(), transactions)
