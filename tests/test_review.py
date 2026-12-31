import pytest

from finances import categories
from finances.importers import Transaction
from finances.review import to_review
from finances.summary import month_summary
from finances.sync import store

IN, OUT = "CRDT", "DBIT"


def txn(day, cents, direction, description, account="main"):
    return Transaction(account, account.title(), day, cents, direction, description)


def reasons(conn, month="2026-01"):
    """What is said about each payment, by its text."""
    transactions = month_summary(conn, month).transactions
    found = to_review(conn, month, transactions)
    return {t.description: found[t.id] for t in transactions if t.id in found}


def move(conn, description, category, whole_merchant=False):
    ids = {c.name: c.id for c in categories.all_categories(conn)}
    row = conn.execute("SELECT id FROM transactions WHERE description = ?", (description,)).fetchone()
    categories.assign(conn, row["id"], ids[category], whole_merchant)


def test_nothing_to_say_about_a_normal_month(conn):
    store(conn, [
        txn("2026-01-01", 200000, IN, "NOMINA ACME"), txn("2026-01-02", 5000, OUT, "MERCADONA"),
        txn("2026-01-05", 30000, OUT, "TRASPASO AHORRO"), txn("2026-01-05", 30000, IN, "TRASPASO", "savings"),
    ])
    assert reasons(conn) == {}


def test_uncategorized_is_always_listed(conn):
    store(conn, [txn("2026-01-02", 500, OUT, "TIENDA RARA"), txn("2026-01-03", 600, IN, "")])
    assert reasons(conn) == {"TIENDA RARA": ["Aún sin categoría"], "": ["Aún sin categoría"]}
    move(conn, "TIENDA RARA", "Sin categoría")
    assert "TIENDA RARA" in reasons(conn)
    move(conn, "TIENDA RARA", "Compras")
    assert "TIENDA RARA" not in reasons(conn)


@pytest.mark.parametrize("text, listed", [
    ("ZARA", True), ("ABONO ZARA", True), ("DEVOLUCION ZARA", False), ("Devolución ZARA 0021", False),
    ("ZARA REFUND", False), ("Reembolso Zara", False), ("ZARA DEVOLUCIONES", False),
])
def test_money_in_of_an_expense_category(conn, text, listed):
    store(conn, [txn("2026-01-02", 500, IN, text)])
    assert reasons(conn) == ({text: ["Es dinero que entra, pero «Compras» es de gastos"]} if listed else {})


def test_money_out_of_an_income_category(conn):
    store(conn, [txn("2026-01-02", 500, OUT, "NOMINA EMPLEADA")])
    assert reasons(conn) == {"NOMINA EMPLEADA": ["Es dinero que sale, pero «Nómina» es de ingresos"]}


@pytest.mark.parametrize("whole_merchant", [False, True])
@pytest.mark.parametrize("direction, text, category", [(IN, "ZARA", "Compras"), (OUT, "NOMINA X", "Nómina")])
def test_choosing_the_category_ends_the_warning(conn, direction, text, category, whole_merchant):
    store(conn, [txn("2026-01-02", 500, direction, text)])
    assert text in reasons(conn)
    move(conn, text, category, whole_merchant)  # the same category, now on purpose
    assert reasons(conn) == {}


MAYBE = "Quizá sea un traspaso entre tus cuentas"


@pytest.mark.parametrize("day, cents, direction, account, listed", [
    ("2026-01-10", 9000, IN, "savings", True),
    ("2026-01-13", 9000, IN, "savings", True),
    ("2026-01-07", 9000, IN, "savings", True),
    ("2026-01-14", 9000, IN, "savings", False),  # 4 days
    ("2026-01-10", 9001, IN, "savings", False),
    ("2026-01-10", 9000, OUT, "savings", False),
    ("2026-01-10", 9000, IN, "main", False),  # same account
])
def test_same_amount_in_and_out_of_two_accounts(conn, day, cents, direction, account, listed):
    store(conn, [txn("2026-01-10", 9000, OUT, "MERCADONA"), txn(day, cents, direction, "LIDL REFUND", account)])
    assert reasons(conn) == ({"MERCADONA": [MAYBE], "LIDL REFUND": [MAYBE]} if listed else {})


def test_a_transfer_between_two_months(conn):
    store(conn, [txn("2026-01-31", 9000, OUT, "MERCADONA"), txn("2026-02-02", 9000, IN, "LIDL REFUND", "savings")])
    assert reasons(conn) == {"MERCADONA": [MAYBE]}
    assert reasons(conn, "2026-02") == {"LIDL REFUND": [MAYBE]}


def test_the_other_half_of_a_transfer_is_still_listed(conn):
    store(conn, [txn("2026-01-10", 9000, OUT, "ENVIO"), txn("2026-01-11", 9000, IN, "ABONO", "savings")])
    both = ["Aún sin categoría", MAYBE]
    assert reasons(conn) == {"ENVIO": both, "ABONO": both}
    move(conn, "ENVIO", "Traspasos")
    assert reasons(conn) == {"ABONO": both}
    move(conn, "ABONO", "Traspasos")
    assert reasons(conn) == {}


def test_warnings_change_nothing(conn):
    store(conn, [txn("2026-01-10", 9000, OUT, "ENVIO"), txn("2026-01-11", 9000, IN, "ZARA", "savings")])
    before = list(conn.iterdump())
    assert len(reasons(conn)) == 2
    assert list(conn.iterdump()) == before


def category(conn, name):
    return next(c.id for c in categories.all_categories(conn) if c.name == name)


@pytest.mark.parametrize("whole_merchant", [False, True])
def test_warns_again_when_a_deleted_category_took_the_choice_elsewhere(conn, whole_merchant):
    store(conn, [txn("2026-01-02", 500, OUT, "KIOSCO")])
    move(conn, "KIOSCO", "Comida", whole_merchant)
    categories.delete(conn, category(conn, "Comida"), category(conn, "Nómina"))
    assert reasons(conn) == {"KIOSCO": ["Es dinero que sale, pero «Nómina» es de ingresos"]}
    move(conn, "KIOSCO", "Nómina", whole_merchant)  # confirmed by hand
    assert reasons(conn) == {}


@pytest.mark.parametrize("whole_merchant", [False, True])
def test_warns_again_when_a_category_counts_differently(conn, whole_merchant):
    store(conn, [txn("2026-01-02", 500, OUT, "KIOSCO")])
    move(conn, "KIOSCO", "Comida", whole_merchant)
    categories.update(conn, category(conn, "Comida"), "Comida", "expense")  # only the name
    move(conn, "KIOSCO", "Comida", whole_merchant)
    assert reasons(conn) == {}
    categories.update(conn, category(conn, "Comida"), "Comida", "income")
    assert reasons(conn) == {"KIOSCO": ["Es dinero que sale, pero «Comida» es de ingresos"]}


def test_a_choice_for_the_payment_is_not_undone_by_its_merchant(conn):
    store(conn, [txn("2026-01-02", 500, OUT, "KIOSCO")])
    move(conn, "KIOSCO", "Comida", whole_merchant=True)
    move(conn, "KIOSCO", "Nómina")
    categories.delete(conn, category(conn, "Comida"), category(conn, "Casa"))
    assert reasons(conn) == {}
