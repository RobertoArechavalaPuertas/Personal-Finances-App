"""Connect a bank, bring its payments, and disconnect it."""

import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlsplit

from finances import balances as bank_balances, inbox
from finances.dates import full_date
from finances.enable_banking import (
    PERIOD_NOT_AVAILABLE, SESSION_ENDED, Bank, EnableBanking, EnableBankingError,
)
from finances.importers import ImportFileError, parse_bank_payments
from finances.origins import environments_used
from finances.sync import store

CALLBACK_PATH = "/bank/callback"
# The only real banks allowed, by their name in Enable Banking. See docs/SECURITY.md.
REAL_BANKS = ("Kutxabank",)
# Banks allow about four automatic questions a day.
TIME_BETWEEN_UPDATES = timedelta(hours=6)
WARN_BEFORE_ACCESS_ENDS = timedelta(days=7)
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
    error: str | None = None  # of the last time the bank was asked
    reads_balance: bool = True  # the user gave permission for it too

    @property
    def expired(self) -> bool:
        return self.valid_until <= datetime.now(UTC)

    @property
    def problem(self) -> str | None:
        """What the user should do something about."""
        if self.expired:
            return f"El acceso a {self.bank} ha caducado. Vuelve a conectarlo."
        if self.error:
            return f"No se ha podido actualizar {self.bank}. {self.error}"
        if self.valid_until <= datetime.now(UTC) + WARN_BEFORE_ACCESS_ENDS:
            ends = full_date(self.valid_until.date().isoformat())
            return f"El acceso a {self.bank} caduca el {ends}. Vuelve a conectarlo para renovarlo."
        return None


@dataclass(frozen=True)
class AccountUpdate:
    bank: str
    account: str
    added: int = 0
    already_there: int = 0
    pending: int = 0
    undated: int = 0
    gap_since: str | None = None  # the bank no longer gives every payment since this day
    error: str | None = None
    balance_error: str | None = None  # the payments did arrive


@dataclass(frozen=True)
class AccountBalance:
    """How much money there is in an account, as the bank last said."""

    bank: str
    account: str
    cents: int | None  # None until the bank says it
    available: bool  # or booked: without what is held
    read_at: datetime | None


def names(client: EnableBanking) -> list[str]:
    """The banks that can be connected."""
    return sorted({b.name for b in _allowed(client, client.application()[0])}, key=str.casefold)


def _allowed(client: EnableBanking, environment: str) -> list[Bank]:
    if environment not in ("SANDBOX", "PRODUCTION"):
        raise EnableBankingError(f"Entorno de Enable Banking desconocido: {environment!r}.")
    return [b for b in client.banks() if environment == "SANDBOX" or b.name in REAL_BANKS]


def start(
    conn: sqlite3.Connection, client: EnableBanking, bank_name: str, host: str = "", allow_real: bool = True
) -> str:
    """Return the web address where the user gives permission to read this bank.

    `host` is where the user has the app open, to come back to the same place if possible.
    """
    environment, addresses = client.application()
    if environment != "SANDBOX" and not allow_real:
        raise EnableBankingError(
            "Con --phone no se puede usar un banco real, porque la conexión no va cifrada. Mira el README."
        )
    _check_no_mix(conn, environment)
    ours = [a for a in addresses if isinstance(a, str) and urlsplit(a).path == CALLBACK_PATH]
    return_address = next((a for a in ours if urlsplit(a).netloc == host), ours[0] if ours else None)
    if return_address is None:
        raise EnableBankingError(
            f"Añade http://localhost:8000{CALLBACK_PATH} a las direcciones de vuelta (redirect URLs)"
            " de tu aplicación de Enable Banking."
        )
    bank = next((b for b in _allowed(client, environment) if b.name == bank_name), None)
    if bank is None:
        raise EnableBankingError(f"{bank_name!r} no está disponible.")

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
            "INSERT INTO pending_connections (state, bank, valid_until, started_at, environment, reads_balance)"
            " VALUES (?, ?, ?, ?, ?, 1)",
            (state, bank.name, valid_until.isoformat(), now.isoformat(), environment),
        )
    return address


def _check_no_mix(conn: sqlite3.Connection, environment: str) -> None:
    """Real and fake payments must never be in the same database."""
    used = environments_used(conn)
    has_payments = conn.execute("SELECT EXISTS (SELECT 1 FROM transactions)").fetchone()[0]
    if used - {environment} or (environment == "PRODUCTION" and not used and has_payments):
        raise EnableBankingError(
            "Esta base de datos tiene otros datos, y no se deben mezclar movimientos reales y ficticios."
            " Sigue «Empezar con una base de datos vacía» en el README. No se ha cambiado nada."
        )


def finish(conn: sqlite3.Connection, client: EnableBanking, code: str, state: str) -> str | None:
    """Complete a connection when the user comes back from the bank.

    Return a warning if the access it replaces could not be closed.
    """
    oldest = (datetime.now(UTC) - TIME_TO_RETURN).isoformat()
    with conn:  # each start can be finished only once
        started = conn.execute(
            "DELETE FROM pending_connections WHERE state = ? AND started_at >= ?"
            " RETURNING bank, valid_until, environment, reads_balance",
            (state, oldest),
        ).fetchone()
    if started is None:
        raise EnableBankingError("Esta conexión ya se ha usado o ha tardado demasiado. Empieza de nuevo.")
    _check_no_mix(conn, started["environment"])
    session = client.open_session(code)
    before = conn.execute(
        "SELECT session_id, valid_until FROM bank_connections WHERE bank = ?", (started["bank"],)
    ).fetchone()
    with conn:
        conn.execute("INSERT OR IGNORE INTO environments_used VALUES (?)", (started["environment"],))
        conn.execute("DELETE FROM bank_connections WHERE bank = ?", (started["bank"],))
        conn.execute(
            "INSERT INTO bank_connections (bank, session_id, valid_until, reads_balance) VALUES (?, ?, ?, ?)",
            (started["bank"], session.id, started["valid_until"], started["reads_balance"]),
        )
        conn.executemany(
            "INSERT OR REPLACE INTO bank_accounts (bank, account, uid, name) VALUES (?, ?, ?, ?)",
            [(started["bank"], a.account, a.uid, a.name) for a in session.accounts],
        )
    if before is None or before["session_id"] == session.id:
        return None
    try:
        _close(client, before["session_id"])
    except EnableBankingError as error:
        return (
            f"{started['bank']} está conectado, pero no se ha podido cerrar el acceso que diste antes. {error}"
            f" Caduca solo el {full_date(before['valid_until'][:10])}."
        )
    return None


def connections(conn: sqlite3.Connection) -> list[Connection]:
    result = []
    for row in conn.execute("SELECT * FROM bank_connections ORDER BY bank").fetchall():
        accounts = conn.execute(
            "SELECT name, last_updated, problem FROM bank_accounts WHERE bank = ? ORDER BY name, account",
            (row["bank"],),
        ).fetchall()
        updates = [a["last_updated"] for a in accounts]
        result.append(Connection(
            row["bank"],
            datetime.fromisoformat(row["valid_until"]),
            [a["name"] for a in accounts],
            min(updates) if updates and None not in updates else None,
            next((a["problem"] for a in accounts if a["problem"]), None),
            bool(row["reads_balance"]),
        ))
    return result


def balances(conn: sqlite3.Connection) -> list[AccountBalance]:
    return [
        AccountBalance(
            row["bank"], row["name"], row["balance_cents"], bool(row["balance_is_available"]),
            row["balance_read_at"] and datetime.fromisoformat(row["balance_read_at"]).astimezone(),
        )
        for row in conn.execute("SELECT * FROM bank_accounts ORDER BY bank, name, account")
    ]


def due(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """The accounts that can be asked again without the user."""
    before = (datetime.now(UTC) - TIME_BETWEEN_UPDATES).isoformat()
    return conn.execute(
        "SELECT * FROM bank_accounts WHERE checked_at IS NULL OR checked_at <= ? ORDER BY bank, name, account",
        (before,),
    ).fetchall()


def note_problem(conn: sqlite3.Connection, accounts: list[sqlite3.Row], problem: str | None) -> None:
    """Remember that the bank was asked just now, and what went wrong."""
    with conn:
        conn.executemany(
            "UPDATE bank_accounts SET checked_at = ?, problem = ? WHERE bank = ? AND account = ?",
            [(datetime.now(UTC).isoformat(), problem, a["bank"], a["account"]) for a in accounts],
        )


def update(
    conn: sqlite3.Connection, client: EnableBanking, accounts: list[sqlite3.Row] | None = None
) -> list[AccountUpdate]:
    """Bring new payments, from every account unless told which. One failing doesn't stop the rest."""
    if accounts is None:
        accounts = conn.execute("SELECT * FROM bank_accounts ORDER BY bank, name, account").fetchall()
    return [_update_account(conn, client, account) for account in accounts]


def _update_account(
    conn: sqlite3.Connection, client: EnableBanking, row: sqlite3.Row
) -> AccountUpdate:
    today = date.today()
    note_problem(conn, [row], None)  # before asking: a question counts even if the app stops here
    # The first time, right after giving permission, banks share the most history.
    since = row["last_updated"] and date.fromisoformat(row["last_updated"]) - DAYS_READ_AGAIN
    try:
        items, cut = _transactions(client, row["uid"], since)
        parsed = parse_bank_payments(items, row["account"], row["name"])
    except (EnableBankingError, ImportFileError) as error:
        note_problem(conn, [row], str(error))
        return AccountUpdate(row["bank"], row["name"], error=str(error))
    result = store(conn, parsed.transactions, inbox.is_news(conn, row["account"]))
    # Nothing is missing if the payments still go back to the last update.
    reached = any(t.booking_date <= row["last_updated"] for t in parsed.transactions) if cut else True
    with conn:
        conn.execute(
            "UPDATE bank_accounts SET last_updated = ? WHERE bank = ? AND account = ?",
            (today.isoformat(), row["bank"], row["account"]),
        )
    return AccountUpdate(
        row["bank"], row["name"], result.added, result.already_there, parsed.pending, parsed.undated,
        gap_since=row["last_updated"] if cut and not reached else None,
        balance_error=_update_balance(conn, client, row),
    )


def _update_balance(conn: sqlite3.Connection, client: EnableBanking, row: sqlite3.Row) -> str | None:
    """Keep what the bank says there is now, or return why not. The last one stays, with its date."""
    allowed = conn.execute(
        "SELECT reads_balance FROM bank_connections WHERE bank = ?", (row["bank"],)
    ).fetchone()
    if not allowed or not allowed["reads_balance"]:
        return None
    try:
        found = bank_balances.best(client.balances(row["uid"]))
    except EnableBankingError as error:
        return str(error)
    if found is None:
        return "El banco no ha dado ningún saldo que la app pueda usar."
    with conn:
        conn.execute(
            "UPDATE bank_accounts SET balance_cents = ?, balance_is_available = ?, balance_read_at = ?"
            " WHERE bank = ? AND account = ?",
            (*found, datetime.now(UTC).isoformat(), row["bank"], row["account"]),
        )
    return None


def _transactions(client: EnableBanking, uid: str, since: date | None) -> tuple[list[dict], bool]:
    """The payments since a day, and whether the bank refused to go back that far."""
    if since is None:
        return client.transactions(uid, None, longest=True), False
    try:
        return client.transactions(uid, since), False
    except EnableBankingError as error:
        if error.code != PERIOD_NOT_AVAILABLE:
            raise
    # Many banks only give the last 90 days, some time after the permission.
    return client.transactions(uid, since, longest=True), True


def disconnect(conn: sqlite3.Connection, client: EnableBanking, bank_name: str) -> None:
    """End the app's access to a bank. Payments already loaded stay."""
    row = conn.execute(
        "SELECT session_id FROM bank_connections WHERE bank = ?", (bank_name,)
    ).fetchone()
    if row is None:
        return
    _close(client, row["session_id"])
    forget(conn, bank_name)


def _close(client: EnableBanking, session_id: str) -> None:
    try:
        client.close_session(session_id)
    except EnableBankingError as error:
        if error.code not in SESSION_ENDED:
            raise


def forget(conn: sqlite3.Connection, bank_name: str) -> None:
    """Remove a connection only from this app, for when Enable Banking refuses to end it."""
    with conn:
        conn.execute("DELETE FROM bank_connections WHERE bank = ?", (bank_name,))
