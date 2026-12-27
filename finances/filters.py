"""What the dashboard shows: a month, maybe one category, and an order.

Filters travel in the web address. A value that is not valid is replaced by its default.
"""

import re
from dataclasses import dataclass, replace
from datetime import date, timedelta
from urllib.parse import urlencode

from finances.categories import Category
from finances.summary import MonthTransaction

NEWEST = "newest"
HIGHEST_EXPENSE = "expense"
SORTS = {NEWEST: "Newest first", HIGHEST_EXPENSE: "Highest expense first"}


@dataclass(frozen=True)
class Filters:
    month: date  # its first day
    category: Category | None = None
    sort: str = NEWEST

    @property
    def address(self) -> str:
        values = {"month": f"{self.month:%Y-%m}"}
        if self.category:
            values["category"] = self.category.id
        if self.sort != NEWEST:
            values["sort"] = self.sort
        return f"/dashboard?{urlencode(values)}"

    @property
    def previous(self) -> "Filters":
        return replace(self, month=(self.month - timedelta(days=1)).replace(day=1))

    @property
    def next(self) -> "Filters":
        return replace(self, month=(self.month + timedelta(days=31)).replace(day=1))

    @property
    def removed(self) -> "Filters":
        return Filters(self.month)

    def apply(self, transactions: list[MonthTransaction]) -> list[MonthTransaction]:
        """Filter and order transactions that come newest first."""
        if self.category:
            transactions = [t for t in transactions if t.category.id == self.category.id]
        if self.sort == HIGHEST_EXPENSE:
            # Money out by amount, then money in, still newest first.
            transactions = sorted(transactions, key=lambda t: min(t.signed_cents, 0))
        return transactions


def read_filters(month: str, category: str, sort: str, categories: list[Category]) -> Filters:
    return Filters(
        _parse_month(month) or date.today().replace(day=1),
        {str(c.id): c for c in categories}.get(category),
        sort if sort in SORTS else NEWEST,
    )


def _parse_month(text: str) -> date | None:
    if not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", text):
        return None
    return date.fromisoformat(f"{text}-01")
