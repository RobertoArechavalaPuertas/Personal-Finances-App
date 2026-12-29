"""One month's income, expenses and totals by category. All amounts are cents.

Everything comes from the bank's payments. This module adds them up and changes nothing.
"""

import sqlite3
from collections import Counter
from dataclasses import dataclass

from finances.categories import UNCATEGORIZED, Categorizer, Category, merchant_of


@dataclass(frozen=True)
class MonthTransaction:
    id: int
    booking_date: str
    account_name: str
    description: str
    payment_text: str
    signed_cents: int
    category: Category
    has_merchant: bool
    is_chosen: bool  # the user picked the category, for it or for its merchant
    may_be_transfer: bool  # its text says so, but it was with someone


@dataclass(frozen=True)
class MonthSummary:
    income_by_category: list[tuple[str, int]]
    expenses_by_category: list[tuple[str, int]]
    transactions: list[MonthTransaction]
    # How the cards are reached from what the bank shows. See `docs/PRODUCT.md`.
    money_in: int
    money_out: int
    not_counted_in: int
    not_counted_out: int
    # Money in of an expense category (a refund), or out of an income one. It lowers its own
    # category, so it is taken off both money in and money out.
    set_off_by_category: list[tuple[str, int]]

    @property
    def income(self) -> int:
        return sum(cents for _, cents in self.income_by_category)

    @property
    def expenses(self) -> int:
        return sum(cents for _, cents in self.expenses_by_category)

    @property
    def balance(self) -> int:
        return self.income - self.expenses


def as_shown(row: sqlite3.Row, categorizer: Categorizer) -> MonthTransaction:
    """A row of the transactions table, with its category."""
    return MonthTransaction(
        row["id"], row["booking_date"], row["account_name"], row["description"], row["payment_text"],
        row["cents"] if row["direction"] == "CRDT" else -row["cents"],
        categorizer.category_of(row["description"], row["category_id"], row["payment_text"]),
        bool(merchant_of(row["description"])),
        categorizer.is_chosen(row["description"], row["category_id"], bool(row["choice_moved"])),
        categorizer.may_be_transfer(row["description"], row["payment_text"]),
    )


def month_summary(conn: sqlite3.Connection, month: str) -> MonthSummary:
    """Summarize a month written as YYYY-MM."""
    categorizer = Categorizer(conn)
    rows = conn.execute(
        "SELECT * FROM transactions WHERE substr(booking_date, 1, 7) = ?"
        " ORDER BY booking_date DESC, id DESC",
        (month,),
    )
    income, expenses, set_off, transactions = Counter(), Counter(), Counter(), []
    moved = Counter()  # by direction
    not_counted = Counter()
    for row in rows:
        transaction = as_shown(row, categorizer)
        signed, category = transaction.signed_cents, transaction.category
        if category.kind == "income" or (category.kind == UNCATEGORIZED and signed > 0):
            income[category.name] += signed
        elif category.kind != "ignored":
            expenses[category.name] -= signed  # so a refund lowers its category
        moved[row["direction"]] += row["cents"]
        if category.kind == "ignored":
            not_counted[row["direction"]] += row["cents"]
        elif (category.kind, row["direction"]) in (("expense", "CRDT"), ("income", "DBIT")):
            set_off[category.name] += row["cents"]
        transactions.append(transaction)
    return MonthSummary(
        income.most_common(), expenses.most_common(), transactions,
        moved["CRDT"], moved["DBIT"], not_counted["CRDT"], not_counted["DBIT"], set_off.most_common(),
    )
