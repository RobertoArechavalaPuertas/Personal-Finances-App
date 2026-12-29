"""What the dashboard shows: a month, and maybe only one category or the payments to review.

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
    review: bool = False  # never together with a category

    @property
    def values(self) -> dict[str, str]:
        values = {"month": f"{self.month:%Y-%m}"}
        if self.category:
            values["category"] = str(self.category.id)
        if self.review:
            values["show"] = "review"
        return values

    @property
    def address(self) -> str:
        return f"/dashboard?{urlencode(self.values)}"

    @property
    def analytics(self) -> str:
        """The charts of the same month, which are always about every category."""
        return f"/analytics?month={self.month:%Y-%m}"

    @property
    def edit_categories(self) -> str:
        return f"/categories?{urlencode(self.values)}"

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
        return replace(self, category=category, review=False)

    def to_review(self) -> "Filters":
        return replace(self, category=None, review=True)

    def apply(
        self, transactions: list[MonthTransaction], reasons: dict[int, list[str]]
    ) -> list[MonthTransaction]:
        if self.review:
            return [t for t in transactions if t.id in reasons]
        if self.category is None:
            return transactions
        return [t for t in transactions if t.category.id == self.category.id]


def place_after(before: list[int], after: set[int], changed: int) -> int | None:
    """Where to look in a list after a change in one of its payments, by their ids.

    The same payment if it is still there. If not, the next one that is left, or else the
    one before: a change for a whole merchant can take several out.
    """
    if changed in after:
        return changed
    if changed not in before:
        return None
    position = before.index(changed)
    nearest = before[position + 1:] + before[:position][::-1]
    return next((id for id in nearest if id in after), None)


def read_filters(month: str, category: str, show: str, categories: list[Category]) -> Filters:
    review = show == "review"
    return Filters(
        _parse_month(month) or date.today().replace(day=1),
        None if review else {str(c.id): c for c in categories}.get(category),
        review,
    )


def _parse_month(text: str) -> date | None:
    if not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", text):
        return None
    return date.fromisoformat(f"{text}-01")
