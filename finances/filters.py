"""What the dashboard shows: a month, and maybe only one category.

Filters travel in the web address. A value that is not valid is replaced by its default.
"""

import re
from dataclasses import dataclass, replace
from datetime import date, timedelta
from urllib.parse import urlencode

from finances.categories import Category
from finances.summary import MonthTransaction


@dataclass(frozen=True)
class Filters:
    month: date  # its first day
    category: Category | None = None

    @property
    def address(self) -> str:
        values = {"month": f"{self.month:%Y-%m}"}
        if self.category:
            values["category"] = self.category.id
        return f"/dashboard?{urlencode(values)}"

    @property
    def previous(self) -> "Filters":
        return replace(self, month=(self.month - timedelta(days=1)).replace(day=1))

    @property
    def next(self) -> "Filters":
        return replace(self, month=(self.month + timedelta(days=31)).replace(day=1))

    def in_month(self, month: str) -> "Filters":
        """The same category in a month written as YYYY-MM."""
        return replace(self, month=_parse_month(month) or self.month)

    def with_category(self, category: Category | None) -> "Filters":
        return replace(self, category=category)

    def apply(self, transactions: list[MonthTransaction]) -> list[MonthTransaction]:
        if self.category is None:
            return transactions
        return [t for t in transactions if t.category.id == self.category.id]


def read_filters(month: str, category: str, categories: list[Category]) -> Filters:
    return Filters(
        _parse_month(month) or date.today().replace(day=1),
        {str(c.id): c for c in categories}.get(category),
    )


def _parse_month(text: str) -> date | None:
    if not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", text):
        return None
    return date.fromisoformat(f"{text}-01")
