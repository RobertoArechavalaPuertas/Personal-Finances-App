"""Store transactions without ever creating duplicates.

Bank references can't be trusted alone: they may be missing, shared by several
payments, or change after a correction. So every incoming payment is paired with
at most one stored payment, trying the strictest comparison first. Pairing one to
one is what keeps two identical coffees apart. Whatever is left over is new.
"""

import sqlite3
from collections import defaultdict
from collections.abc import Callable
from dataclasses import astuple, dataclass
from datetime import date

from finances.importers import Transaction

MAX_DAYS_MOVED = 7

# Each step pairs payments whose keys are equal. A key of None never matches.
# The text goes before the reference: some references are only the position within the day,
# and a stored payment keeps the category the user chose for it.
SAME_DAY_STEPS: list[Callable] = [
    lambda t: (_money(t), t.booking_date, t.description, t.payment_text, t.reference),
    lambda t: (_money(t), t.booking_date, t.description, t.payment_text),
    lambda t: (_money(t), t.booking_date, t.description, t.reference),
    lambda t: (_money(t), t.booking_date, t.description),
    lambda t: (_money(t), t.booking_date, t.reference) if t.reference else None,
]
MOVED_STEPS: list[Callable] = [
    lambda t: (_money(t), t.description, t.reference),
    lambda t: (_money(t), t.description),
    lambda t: (_money(t), t.reference) if t.reference else None,
]


@dataclass(frozen=True)
class StoreResult:
    added: int
    already_there: int


def store(
    conn: sqlite3.Connection,
    incoming: list[Transaction],
    is_news: Callable[[Transaction], bool] = lambda txn: False,
) -> StoreResult:
    """Add what is new and refresh what the bank changed, all or nothing.

    Added payments for which `is_news` is true wait for the user to look at their category.
    """
    added = 0
    by_account = defaultdict(list)
    for txn in incoming:
        by_account[txn.account].append(txn)
    with conn:
        conn.execute("BEGIN IMMEDIATE")  # two loads at once must not both see "not stored yet"
        for account, batch in by_account.items():
            pairs, new = _match(_stored(conn, account), batch)
            for row_id, txn in pairs:
                conn.execute(
                    "UPDATE transactions SET account=?, account_name=?, booking_date=?, cents=?,"
                    " direction=?, description=?, reference=?, payment_text=?, merchant_code=? WHERE id=?",
                    (*astuple(txn), row_id),
                )
            conn.executemany(
                "INSERT INTO transactions (account, account_name, booking_date, cents,"
                " direction, description, reference, payment_text, merchant_code, is_new)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(*astuple(txn), is_news(txn)) for txn in new],
            )
            added += len(new)
    return StoreResult(added, len(incoming) - added)


def _match(stored: dict[int, Transaction], batch: list[Transaction]):
    """Return (pairs of stored id and incoming payment, new payments)."""
    pairs = []
    left = list(batch)
    for key in SAME_DAY_STEPS:
        left = _pair(stored, left, key, pairs, lambda old, new: True)

    # The bank may have moved a payment to another day. Only believe that when this
    # batch covers the old day and the payment is no longer there.
    first = min(t.booking_date for t in batch)
    last = max(t.booking_date for t in batch)
    stored = {i: t for i, t in stored.items() if first <= t.booking_date <= last}
    for key in MOVED_STEPS:
        left = _pair(stored, left, key, pairs, _days_are_close)
    return pairs, left


def _pair(stored, incoming, key, pairs, allowed) -> list[Transaction]:
    """Move matches out of `stored` into `pairs`; return the incoming ones left."""
    candidates = defaultdict(list)
    for row_id, old in stored.items():
        candidates[key(old)].append(row_id)
    candidates.pop(None, None)
    left = []
    for new in incoming:
        options = candidates.get(key(new), [])
        row_id = next((i for i in options if allowed(stored[i], new)), None)
        if row_id is None:
            left.append(new)
        else:
            options.remove(row_id)
            del stored[row_id]
            pairs.append((row_id, new))
    return left


def _stored(conn: sqlite3.Connection, account: str) -> dict[int, Transaction]:
    rows = conn.execute(
        "SELECT id, account, account_name, booking_date, cents, direction, description,"
        " reference, payment_text, merchant_code"
        " FROM transactions WHERE account = ? ORDER BY id",
        (account,),
    )
    return {row["id"]: Transaction(*row[1:]) for row in rows}


def _money(txn: Transaction) -> tuple[int, str]:
    return txn.cents, txn.direction


def _days_are_close(old: Transaction, new: Transaction) -> bool:
    gap = date.fromisoformat(old.booking_date) - date.fromisoformat(new.booking_date)
    return abs(gap.days) <= MAX_DAYS_MOVED
