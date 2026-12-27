from finances import categories
from finances.importers import Transaction
from finances.summary import month_summary
from finances.sync import store


def txn(day, cents, direction, description):
    return Transaction("main", "Main", day, cents, direction, description)


def test_month_totals(conn):
    store(conn, [
        txn("2026-01-01", 200000, "CRDT", "NOMINA ACME"),
        txn("2026-01-02", 5000, "DBIT", "MERCADONA"),
        txn("2026-01-03", 2500, "DBIT", "LIDL"),
        txn("2026-01-31", 1000, "DBIT", "UNKNOWN SHOP"),
        txn("2026-01-15", 30000, "DBIT", "TRASPASO AHORRO"),
        txn("2025-12-31", 999, "DBIT", "MERCADONA"),
        txn("2026-02-01", 999, "DBIT", "MERCADONA"),
    ])
    month = month_summary(conn, "2026-01")
    assert (month.income, month.expenses, month.balance) == (200000, 8500, 191500)
    assert month.income_by_category == [("Salary", 200000)]
    assert month.expenses_by_category == [("Food", 7500), ("Uncategorized", 1000)]
    assert len(month.transactions) == 5
    assert month.transactions[0].booking_date == "2026-01-31"


def test_refund_lowers_its_category_instead_of_counting_as_income(conn):
    store(conn, [
        txn("2026-01-02", 5000, "DBIT", "ZARA"),
        txn("2026-01-09", 2000, "CRDT", "ZARA"),
    ])
    month = month_summary(conn, "2026-01")
    assert (month.income, month.expenses) == (0, 3000)
    assert month.expenses_by_category == [("Shopping", 3000)]


def test_uncategorized_money_in_is_income(conn):
    store(conn, [
        txn("2026-01-02", 700, "CRDT", "WHO KNOWS"),
        txn("2026-01-02", 300, "DBIT", "WHO KNOWS"),
    ])
    month = month_summary(conn, "2026-01")
    assert (month.income, month.expenses) == (700, 300)


def test_correction_changes_past_months_too(conn):
    store(conn, [txn("2025-11-02", 700, "DBIT", "SOL 1"), txn("2026-01-02", 300, "DBIT", "SOL 2")])
    leisure = next(c.id for c in categories.all_categories(conn) if c.name == "Leisure")
    categories.assign(conn, 2, leisure, whole_merchant=True)
    assert month_summary(conn, "2025-11").expenses_by_category == [("Leisure", 700)]


def test_empty_month(conn):
    month = month_summary(conn, "2026-01")
    assert (month.income, month.expenses, month.balance, month.transactions) == (0, 0, 0, [])


def test_kind_of_category_decides_how_money_counts(conn):
    store(conn, [txn("2026-01-02", 700, "CRDT", "KIOSCO"), txn("2026-01-03", 200, "DBIT", "KIOSCO")])
    for kind, expected in (("income", (500, 0)), ("expense", (0, -500)), ("ignored", (0, 0))):
        categories.create(conn, kind, kind)
        category = categories.all_categories(conn)
        chosen = next(c.id for c in category if c.name == kind)
        categories.assign(conn, 1, chosen, whole_merchant=True)
        month = month_summary(conn, "2026-01")
        assert (month.income, month.expenses) == expected
