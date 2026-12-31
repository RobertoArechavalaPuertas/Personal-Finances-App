"""Pie charts of a month's totals by category, drawn as SVG paths.

The totals come from `summary.py` and are not worked out again here. A pie can only show
positive parts, so categories at zero or below are listed but not drawn.
"""

import math
from dataclasses import dataclass

from finances.money import money

MAX_SLICES = 8
RADIUS = 100  # of the drawing, in its own units
GAP = 1.6  # width of the line between slices
OTHER = "Otras categorías"

# The order in which style.css's slice colors are used, by how many slices there are. Neighbours
# must be told apart with any kind of sight, and the last slice also touches the first.
COLORS = {7: (1, 2, 3, 4, 5, 7, 8)}
EVERY_COLOR = (1, 2, 3, 4, 5, 6, 7, 8)


@dataclass(frozen=True)
class Slice:
    name: str
    cents: int
    start: int  # cents drawn before it, clockwise from the top
    percent: str
    color: str  # a class of style.css
    path: str
    members: tuple[tuple[str, int, str], ...] = ()  # of "Otras categorías": name, cents, percent


@dataclass(frozen=True)
class Separator:
    x: float
    y: float
    width: float


@dataclass(frozen=True)
class Pie:
    slices: list[Slice]
    separators: list[Separator]
    drawn: int  # cents. The percentages are of this
    not_drawn: list[tuple[str, int]]  # at zero or below

    @property
    def description(self) -> str:
        return ", ".join(f"{s.name} {money(s.cents)} ({s.percent})" for s in self.slices)

    @property
    def has_negative(self) -> bool:
        return any(cents < 0 for _, cents in self.not_drawn)


def pie(totals: list[tuple[str, int]]) -> Pie:
    """The chart of a month's totals by category."""
    ordered = sorted(totals, key=lambda total: total[1], reverse=True)
    positive = [total for total in ordered if total[1] > 0]
    drawn = sum(cents for _, cents in positive)
    parts, members = positive, ()
    if len(positive) > MAX_SLICES:
        parts = positive[:MAX_SLICES - 1]
        members = tuple((name, cents, _percent(cents, drawn)) for name, cents in positive[MAX_SLICES - 1:])
    colors = [f"slice-{n}" for n in COLORS.get(len(parts), EVERY_COLOR)]
    if members:
        colors = [f"slice-{n}" for n in EVERY_COLOR]
        colors[len(parts)] = "slice-other"
        parts = [*parts, (OTHER, sum(cents for _, cents, _ in members))]
    slices, start = [], 0
    for (name, cents), color in zip(parts, colors):
        slices.append(Slice(
            name, cents, start, _percent(cents, drawn), color, _path(start, cents, drawn),
            members if color == "slice-other" else (),
        ))
        start += cents
    return Pie(slices, _separators(slices, drawn), drawn, [total for total in ordered if total[1] <= 0])


def _point(cents: float, total: int) -> tuple[float, float]:
    """Where on the edge a part ends: from the top, clockwise."""
    angle = 2 * math.pi * cents / total
    return round(RADIUS * math.sin(angle), 3) + 0.0, round(-RADIUS * math.cos(angle), 3) + 0.0


def _path(start: int, cents: int, total: int) -> str:
    """Two arcs, so that a single category can also be a whole circle."""
    points = (_point(start + part, total) for part in (0, cents / 2, cents))
    first, middle, last = (f"{x:g} {y:g}" for x, y in points)
    arc = f"A{RADIUS} {RADIUS} 0 0 1"
    return f"M0 0L{first}{arc} {middle}{arc} {last}Z"


def _separators(slices: list[Slice], total: int) -> list[Separator]:
    """A line at the start of each slice, thinner beside a tiny one so as not to cover it."""
    if len(slices) < 2:
        return []
    lines = []
    for before, after in zip([slices[-1], *slices], slices):
        thinnest = 2 * math.pi * RADIUS * min(before.cents, after.cents) / total
        lines.append(Separator(*_point(after.start, total), round(min(GAP, thinnest / 3), 3)))
    return lines


def _percent(cents: int, total: int) -> str:
    tenths = (2000 * cents + total) // (2 * total)  # rounded, with whole numbers only
    return f"{tenths // 10},{tenths % 10}\N{NO-BREAK SPACE}%" if tenths else "<0,1\N{NO-BREAK SPACE}%"
