"""The text of a bank payment says what it is even when the other party has a name."""

import pytest

from finances import categories
from finances.importers import Transaction, parse_bank_payments
from finances.review import to_review
from finances.summary import month_summary
from finances.sync import store
from tests.fake_enable_banking import payment


def load(conn, text, name="ANA FICTICIA", direction="DBIT"):
    party = "creditor" if direction == "DBIT" else "debtor"
    item = payment(
        "2026-01-05", credit_debit_indicator=direction, remittance_information=[text],
        **{party: {"name": name}},
    )
    store(conn, parse_bank_payments([item], "hash-1", "Nómina").transactions)
    month = month_summary(conn, "2026-01")
    return month, to_review(conn, "2026-01", month.transactions)


@pytest.mark.parametrize("text, name, direction, category, cards", [
    ("TRASPASO A AHORRO", "ANA FICTICIA", "DBIT", "Transfers", (0, 0)),
    ("NOMINA ENERO", "ACME SL", "CRDT", "Salary", (1000, 0)),
    ("COMPRA EN BAR SOL", "MERCADONA", "DBIT", "Food", (0, 1000)),  # the name goes first
    ("REGALO", "ANA FICTICIA", "DBIT", "Uncategorized", (0, 1000)),
])
def test_rules_also_read_the_text(conn, text, name, direction, category, cards):
    month, _ = load(conn, text, name, direction)
    [t] = month.transactions
    assert (t.description, t.payment_text, t.category.name) == (name, text, category)
    assert (month.income, month.expenses) == cards


def test_a_refund_is_recognized_in_the_text(conn):
    assert load(conn, "DEVOLUCION PEDIDO 12", "ZARA", "CRDT")[1] == {}


def test_a_merchant_is_still_the_other_party(conn):
    load(conn, "TRASPASO A AHORRO")
    travel = next(c.id for c in categories.all_categories(conn) if c.name == "Travel")
    categories.assign(conn, 1, travel, whole_merchant=True)
    month = month_summary(conn, "2026-01")
    assert month.transactions[0].category.name == "Travel"
    assert conn.execute("SELECT merchant FROM merchant_categories").fetchone()[0] == "ANA FICTICIA"


def test_loading_again_fills_in_the_text_of_older_payments(conn):
    store(conn, [Transaction("hash-1", "Nómina", "2026-01-05", 1000, "DBIT", "ANA FICTICIA", "ref-2026-01-05-10.00")])
    month, _ = load(conn, "TRASPASO A AHORRO")
    assert [t.category.name for t in month.transactions] == ["Transfers"]
