"""The month's figures, checked by hand, by a rule that must always hold, and against plain SQL."""

import random
from datetime import date, timedelta

import pytest

from finances import categories, shared
from finances.importers import Transaction, parse_bank_payments, parse_csv
from finances.sample import sample_csv
from finances.summary import month_summary
from finances.sync import store
from tests.fake_enable_banking import payment

IN, OUT = "CRDT", "DBIT"


def txn(day, cents, direction, description, account="main"):
    return Transaction(account, "Main", day, cents, direction, description)


def ids(conn):
    return {c.name: c.id for c in categories.all_categories(conn)}


def move(conn, description, category, whole_merchant=False):
    row = conn.execute("SELECT id FROM transactions WHERE description = ?", (description,)).fetchone()
    categories.assign(conn, row["id"], ids(conn)[category], whole_merchant)


def cards(month):
    return month.income, month.expenses, month.balance


def assert_it_adds_up(month):
    """What the bank shows must lead to the cards, by every road."""
    set_off = sum(cents for _, cents in month.set_off_by_category)
    assert month.money_in - month.money_out == (
        month.income - month.expenses - month.savings + month.not_counted_in - month.not_counted_out
        + month.waiting_in - month.waiting_out
    )
    assert month.income == month.money_in - month.waiting_in - month.not_counted_in - month.savings_in - set_off
    assert month.expenses == month.money_out - month.waiting_out - month.not_counted_out - month.savings_out - set_off
    assert month.balance == month.income - month.expenses - month.savings
    assert all(type(cents) is int for cents in (*cards(month), month.money_in, month.money_out, set_off))


def summary(conn, month="2026-01"):
    result = month_summary(conn, month)
    assert_it_adds_up(result)
    return result


def test_normal_month(conn):
    store(conn, [
        txn("2026-01-01", 200000, IN, "NOMINA ACME"),
        txn("2026-01-02", 5025, OUT, "MERCADONA"),
        txn("2026-01-03", 1000, OUT, "TIENDA RARA"),
    ])
    month = summary(conn)
    assert cards(month) == (200000, 6025, 193975)
    assert (month.money_in, month.money_out) == (200000, 6025)
    assert (month.not_counted_in, month.not_counted_out, month.set_off_by_category) == (0, 0, [])


def test_refund_is_set_off_in_its_category(conn):
    store(conn, [txn("2026-01-02", 5000, OUT, "ZARA"), txn("2026-01-09", 2000, IN, "DEVOLUCION ZARA")])
    month = summary(conn)
    assert cards(month) == (0, 3000, -3000)
    assert (month.money_in, month.money_out) == (2000, 5000)
    assert month.set_off_by_category == [("Compras", 2000)]


def test_refund_without_a_purchase_that_month(conn):
    store(conn, [txn("2025-12-30", 5000, OUT, "ZARA"), txn("2026-01-09", 5000, IN, "DEVOLUCION ZARA")])
    assert cards(summary(conn, "2025-12")) == (0, 5000, -5000)
    assert cards(summary(conn)) == (0, -5000, 5000)


def test_transfer_with_and_without_the_word(conn):
    store(conn, [
        txn("2026-01-05", 25000, OUT, "TRASPASO A AHORRO"),
        txn("2026-01-05", 25000, IN, "TRASPASO DE NOMINA", "savings"),
        txn("2026-01-06", 9000, OUT, "MOVIMIENTO INTERNO"),
        txn("2026-01-06", 9000, IN, "ABONO INTERNO", "savings"),
    ])
    month = summary(conn)
    assert cards(month) == (9000, 9000, 0)
    assert (month.money_in, month.money_out) == (34000, 34000)
    assert (month.not_counted_in, month.not_counted_out) == (25000, 25000)
    move(conn, "MOVIMIENTO INTERNO", "Traspasos")
    move(conn, "ABONO INTERNO", "Traspasos")
    month = summary(conn)
    assert cards(month) == (0, 0, 0)
    assert (month.not_counted_in, month.not_counted_out) == (34000, 34000)


def test_bizum_received_and_sent(conn):
    store(conn, [txn("2026-01-09", 1500, IN, "BIZUM DE ANA"), txn("2026-01-10", 700, OUT, "BIZUM A LUIS")])
    month = summary(conn)
    assert cards(month) == (0, 0, 0)  # they wait for the user
    assert (month.waiting_in, month.waiting_out) == (1500, 700)
    # Ana pays her half of a dinner: moved to Eating out, it lowers that expense.
    move(conn, "BIZUM DE ANA", "Comer fuera")
    assert cards(summary(conn)) == (0, -1500, 1500)
    move(conn, "BIZUM A LUIS", "Ocio")
    assert cards(summary(conn)) == (0, -800, 800)


def test_salary_in_an_expense_category(conn):
    store(conn, [txn("2026-01-01", 200000, IN, "NOMINA ACME"), txn("2026-01-02", 5000, OUT, "MERCADONA")])
    move(conn, "NOMINA ACME", "Comida")
    month = summary(conn)
    assert cards(month) == (0, -195000, 195000)
    assert month.set_off_by_category == [("Comida", 200000)]


def test_purchase_in_an_income_category(conn):
    store(conn, [txn("2026-01-01", 200000, IN, "NOMINA ACME"), txn("2026-01-02", 5000, OUT, "MERCADONA")])
    move(conn, "MERCADONA", "Nómina")
    month = summary(conn)
    assert cards(month) == (195000, 0, 195000)
    assert month.set_off_by_category == [("Nómina", 5000)]


def test_changing_how_a_category_counts(conn):
    store(conn, [txn("2026-01-02", 700, IN, "MERCADONA"), txn("2026-01-03", 200, OUT, "MERCADONA")])
    food = ids(conn)["Comida"]
    for kind, expected, set_off, not_counted in (
        ("expense", (0, -500, 500), [("Comida", 700)], (0, 0)),
        ("income", (500, 0, 500), [("Comida", 200)], (0, 0)),
        ("ignored", (0, 0, 0), [], (700, 200)),
    ):
        categories.update(conn, food, "Comida", kind)
        month = summary(conn)
        assert cards(month) == expected
        assert month.set_off_by_category == set_off
        assert (month.not_counted_in, month.not_counted_out) == not_counted


def test_first_and_last_day_belong_to_the_month(conn):
    store(conn, [
        txn("2028-01-31", 1, OUT, "MERCADONA"), txn("2028-02-01", 10, OUT, "MERCADONA"),
        txn("2028-02-29", 100, OUT, "MERCADONA"), txn("2028-03-01", 1000, OUT, "MERCADONA"),
    ])
    assert [summary(conn, m).expenses for m in ("2028-01", "2028-02", "2028-03")] == [1, 110, 1000]


def test_pending_payments_count_only_once_booked(conn):
    items = [payment("2026-01-05", "10.00"), payment("2026-01-06", "99.99", status="PDNG")]
    parsed = parse_bank_payments(items, "hash-1", "Nómina")
    store(conn, parsed.transactions)
    assert parsed.pending == 1 and cards(summary(conn)) == (0, 1000, -1000)
    items[1]["status"] = "BOOK"
    store(conn, parse_bank_payments(items, "hash-1", "Nómina").transactions)
    assert cards(summary(conn)) == (0, 10999, -10999)


def test_empty_month(conn):
    month = summary(conn)
    assert cards(month) == (0, 0, 0)
    assert (month.money_in, month.money_out, month.set_off_by_category) == (0, 0, [])


def test_a_whole_month_of_the_sample(conn):
    store(conn, parse_csv(sample_csv(date(2026, 3, 31))).transactions)
    for name in ("2026-02", "2026-03"):
        month = summary(conn, name)
        assert cards(month) == (215000, 124272, 90728)
        assert (month.money_in, month.money_out) == (218495, 151267)
        assert (month.not_counted_in, month.not_counted_out) == (0, 25000)
        assert (month.waiting_in, month.waiting_out) == (1500, 0)
        assert month.set_off_by_category == [("Compras", 1995)]


# Payment texts, and the category their built-in rule must lead to, written out by hand.
TEXTS = {
    "MERCADONA": "Comida", "RESTAURANTE SOL": "Comer fuera", "ALQUILER": "Casa", "IBERDROLA": "Facturas",
    "ZARA": "Compras", "NOMINA ACME": "Nómina", "TRASPASO": "Traspasos",
    "TIENDA RARA": None, "BIZUM ANA": None, "TALLER SOL": None,
}

# The same rules as the app, written again without using any of its code.
BY_SQL = """
WITH categorized AS (
    SELECT t.cents, t.direction, t.pays_back,
        CASE WHEN own.description LIKE 'BIZUM%' AND coalesce(c.kind, 'uncategorized') = 'uncategorized'
             THEN 'waiting' ELSE coalesce(c.kind, 'uncategorized') END AS kind
    FROM transactions AS t
    -- What pays back an expense takes everything from that expense.
    JOIN transactions AS own ON own.id = coalesce(t.pays_back, t.id)
    LEFT JOIN merchant_categories AS m ON m.merchant = own.description
    LEFT JOIN texts ON texts.description = own.description
    LEFT JOIN categories AS by_rule ON by_rule.name = texts.category
    LEFT JOIN categories AS c ON c.id = coalesce(own.category_id, m.category_id, by_rule.id)
    WHERE t.booking_date >= :month || '-01' AND t.booking_date < date(:month || '-01', '+1 month')
)
SELECT
    coalesce(sum(CASE WHEN kind = 'income' AND direction = 'CRDT' THEN cents
                      WHEN kind = 'income' THEN -cents
                      WHEN kind = 'uncategorized' AND direction = 'CRDT' AND pays_back IS NULL THEN cents END), 0),
    coalesce(sum(CASE WHEN kind = 'expense' AND direction = 'DBIT' THEN cents
                      WHEN kind = 'expense' THEN -cents
                      WHEN kind = 'uncategorized' AND direction = 'DBIT' THEN cents
                      WHEN kind = 'uncategorized' AND pays_back IS NOT NULL THEN -cents END), 0),
    coalesce(sum(cents) FILTER (WHERE direction = 'CRDT'), 0),
    coalesce(sum(cents) FILTER (WHERE direction = 'DBIT'), 0),
    coalesce(sum(cents) FILTER (WHERE direction = 'CRDT' AND kind = 'ignored'), 0),
    coalesce(sum(cents) FILTER (WHERE direction = 'DBIT' AND kind = 'ignored'), 0),
    coalesce(sum(cents) FILTER (WHERE direction = 'CRDT' AND kind = 'savings'), 0),
    coalesce(sum(cents) FILTER (WHERE direction = 'DBIT' AND kind = 'savings'), 0),
    coalesce(sum(cents) FILTER (WHERE direction = 'CRDT' AND kind = 'waiting'), 0),
    coalesce(sum(cents) FILTER (WHERE direction = 'DBIT' AND kind = 'waiting'), 0),
    coalesce(sum(cents) FILTER (WHERE (kind, direction) IN (VALUES ('expense', 'CRDT'), ('income', 'DBIT'))
                                   OR (kind = 'uncategorized' AND pays_back IS NOT NULL)), 0)
FROM categorized
"""


@pytest.mark.parametrize("seed", range(5))
def test_many_random_payments_add_up_and_match_plain_sql(conn, seed):
    chance = random.Random(seed)
    start = date(2026, 1, 1)
    store(conn, [
        txn(str(start + timedelta(days=chance.randrange(181))), chance.randrange(0, 300000),
            chance.choice((IN, OUT)), chance.choice(list(TEXTS)), chance.choice(("main", "savings")))
        for _ in range(3000)
    ])
    # The user has also made choices: for payments, for merchants, and how a category counts.
    every_id = list(ids(conn).values())
    rows = [row["id"] for row in conn.execute("SELECT id FROM transactions")]
    for row_id in chance.sample(rows, 300):
        categories.assign(conn, row_id, chance.choice(every_id), whole_merchant=False)
    for description in ("TIENDA RARA", "MERCADONA"):
        move(conn, description, chance.choice(list(ids(conn))), whole_merchant=True)
    categories.update(conn, ids(conn)["Facturas"], "Facturas", chance.choice(("expense", "income", "savings", "ignored")))

    # And some of the money in pays back an expense, of any month.
    money_in, money_out = (
        [row["id"] for row in conn.execute("SELECT id FROM transactions WHERE direction = ?", (way,))]
        for way in (IN, OUT)
    )
    linked = 0
    for refund in chance.sample(money_in, 300):
        try:
            shared.link(conn, refund, chance.choice(money_out))
            linked += 1
        except shared.SharedError:  # more than the expense
            pass
    assert linked > 100

    conn.execute("CREATE TEMP TABLE texts (description TEXT, category TEXT)")
    conn.executemany("INSERT INTO texts VALUES (?, ?)", TEXTS.items())
    for number in range(1, 7):
        month = summary(conn, f"2026-{number:02}")
        assert len(month.transactions) > 300
        assert tuple(conn.execute(BY_SQL, {"month": f"2026-{number:02}"}).fetchone()) == (
            month.income, month.expenses, month.money_in, month.money_out,
            month.not_counted_in, month.not_counted_out, month.savings_in, month.savings_out,
            month.waiting_in, month.waiting_out,
            sum(cents for _, cents in month.set_off_by_category),
        )
