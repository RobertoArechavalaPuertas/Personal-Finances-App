"""Connect a bank, bring its payments, and disconnect it."""

import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlsplit

from finances.enable_banking import SESSION_ENDED, EnableBanking, EnableBankingError
from finances.importers import ImportFileError, parse_bank_payments
from finances.sync import store

CALLBACK_PATH = "/bank/callback"
# Real banks wait until the owner has tried the sandbox. See docs/SECURITY.md.
ALLOWED_ENVIRONMENTS = ("SANDBOX",)
MAX_ACCESS = timedelta(days=180)
TIME_TO_RETURN = timedelta(hours=1)
# Banks correct recent payments, so every update reads these days again.
DAYS_READ_AGAIN = timedelta(days=14)


@dataclass(frozen=True)
class Connection:
    bank: str
    valid_until: datetime
    accounts: list[str]
    last_updated: str | None  # of the account that is most behind

    @property
    def expired(self) -> bool:
        return self.valid_until <= datetime.now(UTC)


@dataclass(frozen=True)
class AccountUpdate:
    bank: str
    account: str
    added: int = 0
    already_there: int = 0
    pending: int = 0
    error: str | None = None


def start(conn: sqlite3.Connection, client: EnableBanking, bank_name: str) -> str:
    """Return the web address where the user gives permission to read this bank."""
    environment, addresses = client.application()
    if environment not in ALLOWED_ENVIRONMENTS:
        raise EnableBankingError("Only sandbox applications are allowed for now, not real banks.")
    return_address = next(
        (a for a in addresses if isinstance(a, str) and urlsplit(a).path == CALLBACK_PATH), None
    )
    if return_address is None:
        raise EnableBankingError(
            f"Add http://localhost:8000{CALLBACK_PATH} to the redirect URLs of your"
            " Enable Banking application."
        )
    bank = next((b for b in client.banks() if b.name == bank_name), None)
    if bank is None:
        raise EnableBankingError(f"{bank_name!r} is not available.")

    now = datetime.now(UTC)
    # A minute less than allowed, in case this computer's clock is ahead.
    access = min(MAX_ACCESS, timedelta(seconds=bank.max_access_seconds)) - timedelta(minutes=1)
    valid_until = now + access
    state = secrets.token_urlsafe(32)
    address = client.start(bank.name, return_address, state, valid_until)
    with conn:
        conn.execute(
            "DELETE FROM pending_connections WHERE started_at < ?",
            ((now - TIME_TO_RETURN).isoformat(),),
        )
        conn.execute(
            "INSERT INTO pending_connections VALUES (?, ?, ?, ?)",
            (state, bank.name, valid_until.isoformat(), now.isoformat()),
        )
    return address


def finish(conn: sqlite3.Connection, client: EnableBanking, code: str, state: str) -> None:
    """Complete a connection when the user comes back from the bank."""
    oldest = (datetime.now(UTC) - TIME_TO_RETURN).isoformat()
    with conn:  # each start can be finished only once
        started = conn.execute(
            "DELETE FROM pending_connections WHERE state = ? AND started_at >= ?"
            " RETURNING bank, valid_until",
            (state, oldest),
        ).fetchone()
    if started is None:
        raise EnableBankingError("This connection was already used, or took too long. Start again.")
    session = client.open_session(code)
    with conn:
        conn.execute("DELETE FROM bank_connections WHERE bank = ?", (started["bank"],))
        conn.execute(
            "INSERT INTO bank_connections VALUES (?, ?, ?)",
            (started["bank"], session.id, started["valid_until"]),
        )
        conn.executemany(
            "INSERT OR REPLACE INTO bank_accounts (bank, account, uid, name) VALUES (?, ?, ?, ?)",
            [(started["bank"], a.account, a.uid, a.name) for a in session.accounts],
        )


def connections(conn: sqlite3.Connection) -> list[Connection]:
    result = []
    for row in conn.execute("SELECT * FROM bank_connections ORDER BY bank").fetchall():
        accounts = conn.execute(
            "SELECT name, last_updated FROM bank_accounts WHERE bank = ? ORDER BY name, account",
            (row["bank"],),
        ).fetchall()
        updates = [a["last_updated"] for a in accounts]
        result.append(Connection(
            row["bank"],
            datetime.fromisoformat(row["valid_until"]),
            [a["name"] for a in accounts],
            min(updates) if updates and None not in updates else None,
        ))
    return result


def update(conn: sqlite3.Connection, client: EnableBanking) -> list[AccountUpdate]:
    """Bring new payments from every connected account. One failing doesn't stop the rest."""
    accounts = conn.execute("SELECT * FROM bank_accounts ORDER BY bank, name, account").fetchall()
    return [_update_account(conn, client, account) for account in accounts]


def _update_account(
    conn: sqlite3.Connection, client: EnableBanking, row: sqlite3.Row
) -> AccountUpdate:
    today = date.today()
    # The first time, right after giving permission, banks share the most history.
    since = row["last_updated"] and date.fromisoformat(row["last_updated"]) - DAYS_READ_AGAIN
    try:
        items = client.transactions(row["uid"], since)
        parsed = parse_bank_payments(items, row["account"], row["name"])
    except (EnableBankingError, ImportFileError) as error:
        return AccountUpdate(row["bank"], row["name"], error=str(error))
    result = store(conn, parsed.transactions)
    with conn:
        conn.execute(
            "UPDATE bank_accounts SET last_updated = ? WHERE bank = ? AND account = ?",
            (today.isoformat(), row["bank"], row["account"]),
        )
    return AccountUpdate(
        row["bank"], row["name"], result.added, result.already_there, parsed.pending
    )


def disconnect(conn: sqlite3.Connection, client: EnableBanking, bank_name: str) -> None:
    """End the app's access to a bank. Payments already loaded stay."""
    row = conn.execute(
        "SELECT session_id FROM bank_connections WHERE bank = ?", (bank_name,)
    ).fetchone()
    if row is None:
        return
    try:
        client.close_session(row["session_id"])
    except EnableBankingError as error:
        if error.code not in SESSION_ENDED:
            raise
    with conn:
        conn.execute("DELETE FROM bank_connections WHERE bank = ?", (bank_name,))
