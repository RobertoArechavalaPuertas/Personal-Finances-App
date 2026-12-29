"""Keep payments from files and from a bank apart.

A CSV names an account in its own words and a bank by an identifier, so the same payment
loaded both ways would be stored, and counted, twice. The two are told apart by that:
`parse_csv` uses the account's name as its identifier, and Enable Banking never does.
Enable Banking's JSON files carry the bank's identifier, so they are not a problem.
"""

import sqlite3
from typing import NamedTuple


class FilePayments(NamedTuple):
    count: int
    accounts: list[str]


def file_payments(conn: sqlite3.Connection) -> FilePayments | None:
    """The payments that came from a CSV or the sample, if there are any."""
    rows = conn.execute(
        "SELECT account_name, count(*) FROM transactions WHERE account = account_name"
        " GROUP BY account_name ORDER BY account_name"
    ).fetchall()
    return FilePayments(sum(row[1] for row in rows), [row[0] for row in rows]) if rows else None


def uses_a_real_bank(conn: sqlite3.Connection) -> bool:
    return "PRODUCTION" in environments_used(conn)


def environments_used(conn: sqlite3.Connection) -> set[str]:
    """Whether payments may have come from the sandbox, from real banks, or neither."""
    return {row[0] for row in conn.execute("SELECT environment FROM environments_used")}


def uses_a_bank(conn: sqlite3.Connection) -> bool:
    """Whether a bank is connected, or was: its payments stay after disconnecting."""
    return bool(conn.execute(
        "SELECT EXISTS (SELECT 1 FROM bank_connections)"
        " OR EXISTS (SELECT 1 FROM transactions WHERE account <> account_name)"
    ).fetchone()[0])
