"""One month's income, expenses, savings and totals by category. All amounts are cents.

Everything comes from the bank's payments. This module adds them up and changes nothing.
"""

import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import NamedTuple

from finances.categories import UNCATEGORIZED, Categorizer, Category, is_bizum, merchant_of


class Linked(NamedTuple):
    """The other side of a shared expense."""

    id: int
    booking_date: str
    description: str
    cents: int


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
    is_bizum: bool
    # A Bizum without a category yet, or money linked to one: left out of the totals until then.
    is_waiting: bool
    pays_back: Linked | None = None  # the expense this money pays back
    paid_back: tuple[Linked, ...] = ()  # what others paid back of this expense

    @property
    def share(self) -> int:
        """What an expense really costs the user."""
        return -self.signed_cents - sum(refund.cents for refund in self.paid_back)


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
    savings_in: int  # taken back from the savings
    savings_out: int  # set aside
    waiting_in: int  # Bizums to review
    waiting_out: int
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
    def savings(self) -> int:
        return self.savings_out - self.savings_in

    @property
    def balance(self) -> int:
        return self.income - self.expenses - self.savings


def read_transactions(conn: sqlite3.Connection, where: str, values: tuple = ()) -> list[MonthTransaction]:
    """The payments that meet an SQL condition, newest first, each with its category."""
    rows = conn.execute(
        f"SELECT * FROM transactions WHERE {where} ORDER BY booking_date DESC, id DESC", values
    ).fetchall()
    categorizer = Categorizer(conn)
    refunds = defaultdict(list)
    for refund in conn.execute(
        "SELECT * FROM transactions WHERE pays_back IS NOT NULL ORDER BY booking_date, id"
    ):
        refunds[refund["pays_back"]].append(_linked(refund))
    expenses = {expense["id"]: expense for expense in conn.execute(
        "SELECT * FROM transactions WHERE id IN"
        " (SELECT pays_back FROM transactions WHERE pays_back IS NOT NULL)"
    )}
    return [
        _as_shown(row, categorizer, expenses.get(row["pays_back"]), tuple(refunds.get(row["id"], ())))
        for row in rows
    ]


def _as_shown(
    row: sqlite3.Row, categorizer: Categorizer, expense: sqlite3.Row | None, paid_back: tuple[Linked, ...]
) -> MonthTransaction:
    # What pays back an expense always has the category that the expense has now.
    decides = expense or row
    category = categorizer.category_of(
        decides["description"], decides["category_id"], decides["payment_text"], decides["merchant_code"]
    )
    bizum = is_bizum(row["description"], row["payment_text"])
    waits = category.kind == UNCATEGORIZED and is_bizum(decides["description"], decides["payment_text"])
    return MonthTransaction(
        row["id"], row["booking_date"], row["account_name"], row["description"], row["payment_text"],
        row["cents"] if row["direction"] == "CRDT" else -row["cents"],
        category,
        not bizum and bool(merchant_of(row["description"])),
        categorizer.is_chosen(
            row["description"], row["category_id"], bool(row["choice_moved"]), row["payment_text"]
        ),
        categorizer.may_be_transfer(row["description"], row["payment_text"]),
        bizum,
        waits,
        expense and _linked(expense),
        paid_back,
    )


def _linked(row: sqlite3.Row) -> Linked:
    return Linked(row["id"], row["booking_date"], row["description"], row["cents"])


def month_summary(conn: sqlite3.Connection, month: str) -> MonthSummary:
    """Summarize a month written as YYYY-MM."""
    transactions = read_transactions(conn, "substr(booking_date, 1, 7) = ?", (month,))
    income, expenses, set_off = Counter(), Counter(), Counter()
    moved = Counter()  # by direction
    not_counted = Counter()
    savings = Counter()
    waiting = Counter()
    for t in transactions:
        category, cents = t.category, abs(t.signed_cents)
        direction = "in" if t.signed_cents > 0 else "out"
        # Without a category, money in is income, unless it pays back an expense.
        lowers_uncategorized = category.kind == UNCATEGORIZED and t.pays_back is not None
        moved[direction] += cents
        if t.is_waiting:
            waiting[direction] += cents
            continue
        if category.kind == "ignored":
            not_counted[direction] += cents
            continue
        if category.kind == "savings":
            savings[direction] += cents
            continue
        if category.kind == "income" or (
            category.kind == UNCATEGORIZED and direction == "in" and not lowers_uncategorized
        ):
            income[category.name] += t.signed_cents
        else:
            expenses[category.name] -= t.signed_cents  # so a refund lowers its category
        if lowers_uncategorized or (category.kind, direction) in (("expense", "in"), ("income", "out")):
            set_off[category.name] += cents
    return MonthSummary(
        income.most_common(), expenses.most_common(), transactions,
        moved["in"], moved["out"], not_counted["in"], not_counted["out"],
        savings["in"], savings["out"], waiting["in"], waiting["out"], set_off.most_common(),
    )
