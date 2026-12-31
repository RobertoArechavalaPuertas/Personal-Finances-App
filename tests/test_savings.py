"""Money set aside in an account the app doesn't know: neither income nor an expense, but it lowers the balance."""

import re
import sqlite3
from dataclasses import astuple

import pytest
from fastapi.testclient import TestClient

from finances import categories, db, shared
from finances.review import to_review
from finances.sync import store
from finances.web import create_app
from tests.test_totals import IN, OUT, cards, ids, move, summary, txn

SALARY = txn("2026-01-01", 200000, IN, "NOMINA ACME")
SAVED = txn("2026-01-02", 71800, OUT, "ANA FICTICIA")
FOOD = txn("2026-01-03", 5000, OUT, "MERCADONA")


def test_savings_lower_the_balance_and_are_not_an_expense(conn):
    store(conn, [SALARY, SAVED, FOOD])
    assert cards(summary(conn)) == (200000, 76800, 123200)
    move(conn, "ANA FICTICIA", "Ahorro", whole_merchant=True)
    month = summary(conn)
    assert cards(month) == (200000, 5000, 123200)  # the balance is the same
    assert month.savings == 71800
    assert [name for name, _ in month.expenses_by_category] == ["Comida"]
    assert (month.not_counted_in, month.not_counted_out, month.set_off_by_category) == (0, 0, [])


def test_savings_add_up_every_savings_category(conn):
    categories.create(conn, "Holidays", "savings")
    store(conn, [SAVED, txn("2026-01-09", 10000, OUT, "HUCHA")])
    move(conn, "ANA FICTICIA", "Ahorro")
    move(conn, "HUCHA", "Holidays")
    assert summary(conn).savings == 81800


def test_money_that_comes_back_lowers_the_savings(conn):
    store(conn, [SAVED, txn("2026-01-20", 80000, IN, "ANA FICTICIA")])
    move(conn, "ANA FICTICIA", "Ahorro", whole_merchant=True)
    month = summary(conn)
    assert (month.savings, cards(month)) == (-8200, (0, 0, 8200))


def test_what_pays_back_a_saving_lowers_it(conn):
    store(conn, [SAVED, txn("2026-01-20", 1800, IN, "BIZUM LUIS")])
    move(conn, "ANA FICTICIA", "Ahorro")
    shared.link(conn, 2, 1)
    assert summary(conn).savings == 70000


def test_savings_are_not_up_for_review(conn):
    store(conn, [SAVED, txn("2026-01-02", 71800, IN, "ABONO", "other")])
    move(conn, "ANA FICTICIA", "Ahorro")
    categories.update(conn, ids(conn)["Ahorro"], "Hucha", "savings")
    month = summary(conn)
    assert to_review(conn, "2026-01", [t for t in month.transactions if t.signed_cents < 0]) == {}


def test_what_a_payment_says_is_not_enough_to_count_it_as_savings(conn):
    """As with transfers: anyone can write TRASPASO when paying a third party."""
    categories.update(conn, ids(conn)["Traspasos"], "Traspasos", "savings")
    known = categories.Categorizer(conn)
    assert known.category_of("PEPE FICTICIO", None, "TRASPASO").kind == "uncategorized"
    assert known.category_of("TRASPASO", None).kind == "savings"


@pytest.mark.parametrize("name, kind, expected", [
    ("Mine", "ignored", {"Mine": "ignored", "Ahorro": "savings"}),
    ("savings", "expense", {"savings": "expense"}),  # the user's own one stays as it is
    ("Saving's <b>", "income", {"Saving's <b>": "income", "Ahorro": "savings"}),
])
def test_updating_a_database_keeps_everything(tmp_path, monkeypatch, name, kind, expected):
    path = tmp_path / "old.db"
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS", db.MIGRATIONS[:6])
        old = db.connect(path)
    kinds_before = {c.id: c.kind for c in categories.all_categories(old)}
    old.executemany(
        "INSERT INTO transactions (account, account_name, booking_date, cents, direction, description)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        [astuple(t)[:6] for t in (SALARY, SAVED, FOOD, txn("2026-01-04", 1000, IN, "BIZUM LUIS"))],
    )
    old.execute("INSERT INTO categories (name, kind) VALUES (?, ?)", (name, kind))
    old.execute("UPDATE transactions SET category_id = 5 WHERE id = 2")
    old.execute("UPDATE transactions SET pays_back = 3 WHERE id = 4")
    old.execute("INSERT INTO merchant_categories VALUES ('MERCADONA', 7, 0)")
    old.commit()
    columns = {
        t: ", ".join(row["name"] for row in old.execute(f"PRAGMA table_info({t})"))
        for t in ("transactions", "merchant_categories", "rule_targets")
    }
    before = {t: [tuple(r) for r in old.execute(f"SELECT {c} FROM {t}")] for t, c in columns.items()}
    old.close()
    for _ in range(2):
        conn = db.connect(path)
        assert {t: [tuple(r) for r in conn.execute(f"SELECT {c} FROM {t}")] for t, c in columns.items()} == before
        after = {c.id: c for c in categories.all_categories(conn)}
        assert {i: after[i].kind for i in kinds_before} == kinds_before
        assert {c.name: c.kind for i, c in after.items() if i not in kinds_before} == expected
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO categories (name, kind) VALUES ('x', 'nope')")
        conn.close()
    assert len(list((tmp_path / "backups").iterdir())) == 1


@pytest.fixture
def client(tmp_path):
    client = TestClient(create_app(tmp_path / "web.db"), base_url="http://localhost")
    client.post("/load", files={"file": ("bank.csv", """date,description,amount,currency,account,reference
2026-01-01,NOMINA ACME,2000.00,EUR,Main,1
2026-01-02,ANA FICTICIA,-718.00,EUR,Main,2
2026-01-03,MERCADONA,-50.00,EUR,Main,3
""")})
    options = client.get("/categories").text
    savings = re.search(r'<option value="(\d+)">Ahorro</option>', options)[1]
    client.post("/assign", data={"transaction_id": 2, "category_id": savings, "applies_to": "merchant"})
    return client


def test_the_dashboard_has_a_savings_card(client):
    page = client.get("/dashboard?month=2026-01").text
    assert re.findall(r'<div class="(\w+)"><dt>(.*?)</dt><dd>(.*?)</dd>', page) == [
        ("balance", "Balance", "1.232,00\xa0€"), ("income", "Ingresos", "2.000,00\xa0€"),
        ("expenses", "Gastos", "50,00\xa0€"), ("savings", "Ahorro", "718,00\xa0€"),
    ]
    assert '<span class="amount saved">−718,00\xa0€</span>' in page


def test_the_breakdown_explains_the_savings(client):
    block = re.search(r'<details class="breakdown.*?</details>', client.get("/dashboard?month=2026-01").text, re.S)[0]
    rows = [re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row) for row in re.findall(r"<tr>(.*?)</tr>", block)]
    assert ["Ahorro", "0,00\xa0€", "−718,00\xa0€"] in rows
    assert ["Balance: ingresos − gastos − ahorro", "1.232,00\xa0€"] in rows


def test_savings_are_not_in_the_expenses_chart(client):
    page = client.get("/analytics?month=2026-01").text
    assert "50,00\xa0€" in page and "718,00\xa0€" not in page


def test_a_savings_category_can_be_added(client):
    assert 'name="kind" value="savings"' in client.get("/dashboard").text
    page = client.post("/categories", data={"name": "Holidays", "kind": "savings", "back": "categories"}).text
    assert "Holidays" in page
    page = client.post("/categories", data={"name": "Comida", "kind": "savings"}).text
    assert 'value="savings" checked' in page and 'value="expense" required>' in page
