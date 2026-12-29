from dataclasses import replace

from finances.importers import Transaction
from finances.sync import store

COFFEE = Transaction(
    account="main", account_name="Main", booking_date="2026-01-05",
    cents=180, direction="DBIT", description="CAFE SOL", reference="r1",
)


def rows(conn):
    return [tuple(r) for r in conn.execute(
        "SELECT booking_date, cents, direction, description, reference FROM transactions ORDER BY id"
    )]


def test_same_data_twice_adds_nothing(conn):
    batch = [COFFEE, replace(COFFEE, cents=990, reference="r2", description="LIDL")]
    assert store(conn, batch).added == 2
    before = rows(conn)
    again = store(conn, batch)
    assert (again.added, again.already_there) == (0, 2)
    assert rows(conn) == before


def test_same_data_twice_without_references(conn):
    batch = [replace(COFFEE, reference=None)]
    store(conn, batch)
    assert store(conn, batch).added == 0


def test_two_identical_payments_are_both_kept(conn):
    coffee = replace(COFFEE, reference=None)
    assert store(conn, [coffee, coffee]).added == 2
    assert store(conn, [coffee, coffee]).added == 0
    assert store(conn, [coffee, coffee, coffee]).added == 1


def test_one_reference_shared_by_different_payments(conn):
    """Enable Banking's own sample file does this."""
    batch = [
        COFFEE,
        replace(COFFEE, cents=2000, description="RENT"),
        replace(COFFEE, booking_date="2026-02-05"),
    ]
    assert store(conn, batch).added == 3
    assert store(conn, batch).added == 0


def test_overlapping_periods(conn):
    a, b, c = (replace(COFFEE, booking_date=f"2026-01-0{d}", reference=f"r{d}") for d in (5, 6, 7))
    store(conn, [a, b])
    assert store(conn, [b, c]).added == 1
    assert len(rows(conn)) == 3


def test_order_does_not_matter(conn):
    batch = [COFFEE, replace(COFFEE, reference="r2"), replace(COFFEE, reference=None)]
    store(conn, batch)
    assert store(conn, batch[::-1]).added == 0


def test_changed_reference_updates_the_stored_payment(conn):
    store(conn, [COFFEE])
    assert store(conn, [replace(COFFEE, reference="new")]).added == 0
    assert [r[-1] for r in rows(conn)] == ["new"]


def test_changed_text_with_same_reference_updates(conn):
    store(conn, [COFFEE])
    assert store(conn, [replace(COFFEE, description="CAFE SOL MADRID")]).added == 0
    assert [r[3] for r in rows(conn)] == ["CAFE SOL MADRID"]


def test_bank_moves_the_booking_date(conn):
    """A generated reference changes with the date; the old date is covered but gone."""
    first, last = (
        replace(COFFEE, booking_date=d, reference=d, description="OTHER", cents=1)
        for d in ("2026-01-01", "2026-01-31")
    )
    store(conn, [first, COFFEE, last])
    moved = replace(COFFEE, booking_date="2026-01-07", reference="new")
    assert store(conn, [first, moved, last]).added == 0
    assert ("2026-01-07", 180, "DBIT", "CAFE SOL", "new") in rows(conn)
    assert len(rows(conn)) == 3


def test_a_later_coffee_is_not_mistaken_for_a_moved_one(conn):
    store(conn, [COFFEE])
    later = replace(COFFEE, booking_date="2026-01-07", reference="r2")
    assert store(conn, [later]).added == 1
    assert store(conn, [COFFEE, later]).added == 0


def test_same_day_and_amount_at_another_shop_is_new(conn):
    store(conn, [COFFEE])
    assert store(conn, [replace(COFFEE, reference="r2", description="KIOSCO")]).added == 1


def test_same_payment_in_two_accounts_and_directions(conn):
    batch = [COFFEE, replace(COFFEE, account="savings"), replace(COFFEE, direction="CRDT")]
    assert store(conn, batch).added == 3


def test_a_choice_stays_with_its_payment_when_the_bank_renumbers(conn):
    """Some references are only the position within the day."""
    first = replace(COFFEE, reference="d-1")
    store(conn, [first])
    conn.execute("UPDATE transactions SET category_id = 1")
    conn.commit()
    batch = [replace(COFFEE, description="KIOSCO", reference="d-1"), replace(first, reference="d-2")]
    assert store(conn, batch).added == 1
    chosen = conn.execute("SELECT description, category_id FROM transactions ORDER BY id").fetchall()
    assert [tuple(row) for row in chosen] == [("CAFE SOL", 1), ("KIOSCO", None)]


def test_a_choice_stays_with_its_payment_by_its_text(conn):
    rent, gift = (
        replace(COFFEE, description="ANA", reference=f"d-{n}", payment_text=text)
        for n, text in ((1, "RENT"), (2, "GIFT"))
    )
    store(conn, [rent, gift])
    assert store(conn, [replace(gift, reference="d-1"), replace(rent, reference="d-2")]).added == 0
    texts = conn.execute("SELECT payment_text FROM transactions ORDER BY id").fetchall()
    assert [row[0] for row in texts] == ["RENT", "GIFT"]
