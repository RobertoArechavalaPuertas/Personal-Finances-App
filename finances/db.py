"""The single SQLite file that holds everything."""

import os
import sqlite3
import unicodedata
from pathlib import Path

from finances import backup

FIRST_VERSION = [
    """CREATE TABLE IF NOT EXISTS transactions (
        id INTEGER PRIMARY KEY,
        account TEXT NOT NULL,
        account_name TEXT NOT NULL,
        booking_date TEXT NOT NULL,
        cents INTEGER NOT NULL CHECK (cents >= 0),
        direction TEXT NOT NULL CHECK (direction IN ('DBIT', 'CRDT')),
        description TEXT NOT NULL,
        reference TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS transactions_by_date ON transactions (booking_date)",
    "CREATE TABLE IF NOT EXISTS corrections (merchant TEXT PRIMARY KEY, category TEXT NOT NULL)",
]

EDITABLE_CATEGORIES = [
    """CREATE TABLE categories (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        kind TEXT NOT NULL CHECK (kind IN ('expense', 'income', 'ignored', 'uncategorized'))
    )""",
    """INSERT INTO categories (name, kind) VALUES
        ('Food', 'expense'), ('Eating out', 'expense'), ('Home', 'expense'), ('Bills', 'expense'),
        ('Transport', 'expense'), ('Health', 'expense'), ('Shopping', 'expense'),
        ('Leisure', 'expense'), ('Subscriptions', 'expense'), ('Travel', 'expense'),
        ('Cash', 'expense'), ('Fees', 'expense'), ('Salary', 'income'), ('Other income', 'income'),
        ('Transfers', 'ignored'), ('Uncategorized', 'uncategorized')""",
    # Where each group of built-in rules leads. It starts at the category of the same name
    # and follows it when the user renames, merges or deletes that category.
    """CREATE TABLE rule_targets (
        rule_group TEXT PRIMARY KEY,
        category_id INTEGER NOT NULL REFERENCES categories
    )""",
    """INSERT INTO rule_targets SELECT name, id FROM categories
        WHERE name NOT IN ('Other income', 'Uncategorized')""",
    # Set only when the user moved this one payment by hand.
    "ALTER TABLE transactions ADD COLUMN category_id INTEGER REFERENCES categories",
    """CREATE TABLE merchant_categories (
        merchant TEXT PRIMARY KEY,
        category_id INTEGER NOT NULL REFERENCES categories
    )""",
    """INSERT INTO merchant_categories
        SELECT merchant, categories.id FROM corrections JOIN categories ON name = category""",
    "DROP TABLE corrections",
]

BANK_CONNECTIONS = [
    # A connection was started and we are waiting for the user to come back from the bank.
    """CREATE TABLE pending_connections (
        state TEXT PRIMARY KEY,
        bank TEXT NOT NULL,
        valid_until TEXT NOT NULL,
        started_at TEXT NOT NULL
    )""",
    """CREATE TABLE bank_connections (
        bank TEXT PRIMARY KEY,
        session_id TEXT NOT NULL,
        valid_until TEXT NOT NULL
    )""",
    """CREATE TABLE bank_accounts (
        bank TEXT NOT NULL REFERENCES bank_connections ON DELETE CASCADE,
        account TEXT NOT NULL,
        uid TEXT NOT NULL,
        name TEXT NOT NULL,
        last_updated TEXT,
        PRIMARY KEY (bank, account)
    )""",
]

PAYMENT_TEXT_AND_MOVED_CHOICES = [
    # What the payment says, apart from who it was with. Rules read it too.
    "ALTER TABLE transactions ADD COLUMN payment_text TEXT NOT NULL DEFAULT ''",
    # 1 when the app moved the choice to another category, or its category now counts
    # differently. The user has not confirmed it, so the payment can be up for review again.
    "ALTER TABLE transactions ADD COLUMN choice_moved INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE merchant_categories ADD COLUMN choice_moved INTEGER NOT NULL DEFAULT 0",
]

AUTOMATIC_UPDATES = [
    # 1 while a payment waits for the user to confirm or change its category.
    "ALTER TABLE transactions ADD COLUMN is_new INTEGER NOT NULL DEFAULT 0",
    # When the bank was last asked, whatever it answered, and what went wrong.
    "ALTER TABLE bank_accounts ADD COLUMN checked_at TEXT",
    "ALTER TABLE bank_accounts ADD COLUMN problem TEXT",
    "ALTER TABLE pending_connections ADD COLUMN environment TEXT NOT NULL DEFAULT 'SANDBOX'",
    # SANDBOX or PRODUCTION, from the first connection on. A database never has both.
    "CREATE TABLE environments_used (environment TEXT PRIMARY KEY)",
    "INSERT INTO environments_used SELECT 'SANDBOX' WHERE EXISTS (SELECT 1 FROM bank_connections)",
]

SHARED_EXPENSES = [
    # Only on money that came in, and only when the user said so: the expense it pays back.
    "ALTER TABLE transactions ADD COLUMN pays_back INTEGER REFERENCES transactions",
    "CREATE INDEX transactions_by_expense ON transactions (pays_back) WHERE pays_back IS NOT NULL",
]

SAVINGS = [
    # SQLite can't change the list of kinds a column allows, so a new column takes its place.
    """ALTER TABLE categories ADD COLUMN new_kind TEXT NOT NULL DEFAULT 'expense'
        CHECK (new_kind IN ('expense', 'income', 'savings', 'ignored', 'uncategorized'))""",
    "UPDATE categories SET new_kind = kind",
    "ALTER TABLE categories DROP COLUMN kind",
    "ALTER TABLE categories RENAME COLUMN new_kind TO kind",
    # If the user already has one with this name, it stays as it is.
    """INSERT INTO categories (name, kind) SELECT 'Savings', 'savings'
        WHERE NOT EXISTS (SELECT 1 FROM categories WHERE lower(name) = 'savings')""",
]

ACCOUNT_BALANCES = [
    # Connections made before didn't ask for permission to read the balance.
    "ALTER TABLE pending_connections ADD COLUMN reads_balance INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE bank_connections ADD COLUMN reads_balance INTEGER NOT NULL DEFAULT 0",
    # The last one the bank gave, and when. It can be negative.
    "ALTER TABLE bank_accounts ADD COLUMN balance_cents INTEGER",
    "ALTER TABLE bank_accounts ADD COLUMN balance_is_available INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE bank_accounts ADD COLUMN balance_read_at TEXT",
]

MERCHANT_CODES = [
    # The kind of merchant, as an ISO 18245 code. Empty when the bank doesn't send it.
    "ALTER TABLE transactions ADD COLUMN merchant_code TEXT NOT NULL DEFAULT ''",
]

SPANISH_NAMES = [
    # Only the names the app gave: one the user wrote stays, and none is ever repeated.
    # Where a rule leads doesn't change, because `rule_targets` keeps its own names and ids.
    *(f"""UPDATE categories SET name = '{spanish}' WHERE name = '{english}'
        AND NOT EXISTS (SELECT 1 FROM categories WHERE comparable(name) = comparable('{spanish}'))"""
      for english, spanish in [
          ("Food", "Comida"), ("Eating out", "Comer fuera"), ("Home", "Casa"), ("Bills", "Facturas"),
          ("Transport", "Transporte"), ("Health", "Salud"), ("Shopping", "Compras"), ("Leisure", "Ocio"),
          ("Subscriptions", "Suscripciones"), ("Travel", "Viajes"), ("Cash", "Efectivo"),
          ("Fees", "Comisiones"), ("Salary", "Nómina"), ("Other income", "Otros ingresos"),
          ("Transfers", "Traspasos"), ("Uncategorized", "Sin categoría"), ("Savings", "Ahorro"),
      ]),
    # What the app called an account when the bank gave no name, and the one of the sample.
    # The sample's is also its identifier, so loading it again still adds nothing.
    "UPDATE bank_accounts SET name = 'Cuenta bancaria' WHERE name = 'Bank account'",
    """UPDATE transactions SET account_name = 'Cuenta bancaria'
        WHERE account_name = 'Bank account' AND account <> account_name""",
    """UPDATE transactions SET account = 'Cuenta de ejemplo', account_name = 'Cuenta de ejemplo'
        WHERE account = 'Sample account' AND account_name = 'Sample account'""",
]

# Only ever add to the end: PRAGMA user_version counts how many a database already has.
MIGRATIONS = [FIRST_VERSION, EDITABLE_CATEGORIES, BANK_CONNECTIONS, PAYMENT_TEXT_AND_MOVED_CHOICES,
              AUTOMATIC_UPDATES, SHARED_EXPENSES, SAVINGS, ACCOUNT_BALANCES, MERCHANT_CODES,
              SPANISH_NAMES]


class NotMigratedError(Exception):
    """The database is as it was; the message is shown to the user."""


def connect(path: str | Path) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _only_for_the_owner(path)
    # Each web request opens its own connection, but may use it from two threads.
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        if _version(conn) < len(MIGRATIONS):
            _migrate(conn, path)
    except BaseException:
        conn.close()
        raise
    return conn


def _only_for_the_owner(path: Path) -> None:
    """Other users of this computer must not read the file, also if an earlier version made it."""
    os.close(os.open(path, os.O_RDWR | os.O_CREAT, 0o600))
    if path.stat().st_mode & 0o077:
        path.chmod(0o600)


def _migrate(conn: sqlite3.Connection, path: Path) -> None:
    """Bring the tables up to date, all or nothing, after copying what an existing database has."""
    # As the app compares names: SQLite's own lower() ignores accented letters.
    conn.create_function("comparable", 1, lambda name: unicodedata.normalize("NFC", name).casefold())
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        missing = MIGRATIONS[_version(conn):]  # read again: another request may have won
        if missing and conn.execute("SELECT EXISTS (SELECT 1 FROM sqlite_master)").fetchone()[0]:
            try:
                backup.before(path, "update")
            except (OSError, sqlite3.Error) as error:
                raise NotMigratedError(
                    "Esta versión tiene que actualizar tu base de datos y antes no ha podido hacer una copia."
                    f" Tu base de datos no ha cambiado. El problema: {error}"
                ) from error
        for migration in missing:
            for statement in migration:
                conn.execute(statement)
        conn.execute(f"PRAGMA user_version = {len(MIGRATIONS)}")


def _version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]
