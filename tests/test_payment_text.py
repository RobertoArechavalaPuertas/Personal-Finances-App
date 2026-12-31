"""The text of a bank payment says what it is even when the other party has a name."""

import pytest

from finances import categories
from finances.importers import Transaction, parse_bank_payments
from finances.review import to_review
from finances.summary import month_summary
from finances.sync import store
from tests.fake_enable_banking import payment
from tests.test_totals import assert_it_adds_up

MAYBE = "Quizá sea un traspaso entre tus cuentas"


def load(conn, text, name="ANA FICTICIA", direction="DBIT", amount="10.00"):
    party = "creditor" if direction == "DBIT" else "debtor"
    item = payment(
        "2026-01-05", amount, credit_debit_indicator=direction, remittance_information=[text],
        **{party: name and {"name": name}},
    )
    store(conn, parse_bank_payments([item], "hash-1", "Nómina").transactions)
    return january(conn)


def january(conn):
    month = month_summary(conn, "2026-01")
    assert_it_adds_up(month)
    return month, to_review(conn, "2026-01", month.transactions)


def category_id(conn, name):
    return next(c.id for c in categories.all_categories(conn) if c.name == name)


def figures(month):
    return month.income, month.expenses, month.balance, month.not_counted_in, month.not_counted_out


@pytest.mark.parametrize("text, name, direction, category, cards", [
    ("ALQUILER ENERO", "ANA FICTICIA", "DBIT", "Casa", (0, 1000)),
    ("NOMINA ENERO", "ACME SL", "CRDT", "Nómina", (1000, 0)),
    ("COMPRA EN BAR SOL", "MERCADONA", "DBIT", "Comida", (0, 1000)),  # the name goes first
    ("REGALO", "ANA FICTICIA", "DBIT", "Sin categoría", (0, 1000)),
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
    categories.assign(conn, 1, category_id(conn, "Viajes"), whole_merchant=True)
    month = month_summary(conn, "2026-01")
    assert month.transactions[0].category.name == "Viajes"
    assert conn.execute("SELECT merchant FROM merchant_categories").fetchone()[0] == "ANA FICTICIA"


def test_loading_again_fills_in_the_text_of_older_payments(conn):
    store(conn, [Transaction("hash-1", "Nómina", "2026-01-05", 1000, "DBIT", "ANA FICTICIA", "ref-2026-01-05-10.00")])
    month, _ = load(conn, "ALQUILER ENERO")
    assert [t.category.name for t in month.transactions] == ["Casa"]


@pytest.mark.parametrize("direction, expected", [
    ("DBIT", (0, 45000, -45000, 0, 0)),
    ("CRDT", (45000, 0, 45000, 0, 0)),
])
def test_the_text_alone_does_not_hide_a_payment_with_someone(conn, direction, expected):
    month, reasons = load(conn, "TRASPASO", "TALLER INVENTADO", direction, "450.00")
    assert figures(month) == expected
    assert month.transactions[0].category.name == "Sin categoría"
    assert reasons == {1: ["Aún sin categoría", MAYBE]}


@pytest.mark.parametrize("direction, expected", [
    ("DBIT", (0, 0, 0, 0, 45000)),
    ("CRDT", (0, 0, 0, 45000, 0)),
])
def test_without_a_name_the_text_is_enough(conn, direction, expected):
    month, reasons = load(conn, "TRASPASO", None, direction, "450.00")
    assert figures(month) == expected
    assert month.transactions[0].category.name == "Traspasos"
    assert reasons == {}


@pytest.mark.parametrize("whole_merchant", [False, True])
@pytest.mark.parametrize("name, expected", [
    ("Traspasos", (0, 0, 0, 0, 45000)),
    ("Transporte", (0, 45000, -45000, 0, 0)),
])
def test_what_the_user_chooses_wins_and_ends_the_warning(conn, name, expected, whole_merchant):
    load(conn, "TRASPASO", "TALLER INVENTADO", amount="450.00")
    categories.assign(conn, 1, category_id(conn, name), whole_merchant)
    month, reasons = january(conn)
    assert figures(month) == expected
    assert month.transactions[0].category.name == name
    assert reasons == {}


def test_it_depends_on_how_the_category_counts_not_on_its_name(conn):
    load(conn, "TRASPASO", "TALLER INVENTADO", amount="450.00")
    transfers = category_id(conn, "Traspasos")
    categories.update(conn, transfers, "Entre cuentas", "ignored")
    month, reasons = january(conn)
    assert figures(month) == (0, 45000, -45000, 0, 0) and reasons == {1: ["Aún sin categoría", MAYBE]}

    categories.update(conn, transfers, "Traspasos", "expense")  # now the text hides nothing
    month, reasons = january(conn)
    assert month.expenses_by_category == [("Traspasos", 45000)] and reasons == {}


def test_no_other_rule_can_hide_it_either(conn):
    categories.update(conn, category_id(conn, "Casa"), "Casa", "ignored")
    month, reasons = load(conn, "ALQUILER", "TALLER INVENTADO", amount="450.00")
    assert figures(month) == (0, 45000, -45000, 0, 0) and reasons == {1: ["Aún sin categoría", MAYBE]}
