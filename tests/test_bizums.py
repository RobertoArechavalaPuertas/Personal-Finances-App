"""Bizums wait out of the totals until the user says what each one is. Also starting again."""

import re
import sqlite3
import unicodedata

import pytest
from fastapi.testclient import TestClient

from finances import bank, categories, db, inbox, shared
from finances.categories import CategoryError, is_bizum
from finances.importers import Transaction
from finances.review import to_review
from finances.sync import store
from finances.web import create_app
from tests.fake_enable_banking import BANK, FakeEnableBanking, payment
from tests.test_totals import IN, OUT, cards, ids, move, summary, txn

COURT, ANA, LUIS, SENT = 1, 2, 3, 4


@pytest.fixture
def padel(conn):
    """A court paid in full, two friends who pay their part, and a part paid to someone."""
    store(conn, [
        txn("2026-01-10", 4000, OUT, "CLUB PADDLE NORTE"),
        txn("2026-01-11", 1000, IN, "Envío Bizum paddle"),
        txn("2026-01-11", 1000, IN, "Envío Bizum taxi"),
        txn("2026-01-12", 700, OUT, "Envío Bizum reserva bar"),
    ])
    return conn


def waiting(conn):
    return [t.id for t in inbox.bizums(conn)]


@pytest.mark.parametrize("text", [
    "Envío Bizum paddle", unicodedata.normalize("NFD", "Envío Bizum paddle"), "ENVIO BIZUM PADDLE",
    "envio bizum", "BIZUM 600111222", "BIZUM600111222", "Envío Bizum: cena",
])
def test_what_is_a_bizum(text):
    assert is_bizum(text) and is_bizum("ANA FICTICIA", text)


@pytest.mark.parametrize("text", ["", "ZUMBA GIMNASIO", "BIZUMBA SL", "TRANSFERENCIA A ANA"])
def test_what_is_not_a_bizum(text):
    assert not is_bizum(text)


def test_none_is_sorted_nor_counted(padel):
    month = summary(padel)
    assert cards(month) == (0, 4000, -4000)
    assert (month.waiting_in, month.waiting_out) == (2000, 700)
    assert waiting(padel) == [SENT, LUIS, ANA]
    # They have their own list: not twice.
    assert set(to_review(padel, "2026-01", month.transactions)) <= {COURT}


def test_reviewing_them_makes_them_count(padel):
    shared.link(padel, ANA, COURT)
    shared.link(padel, LUIS, COURT)
    assert cards(summary(padel)) == (0, 2000, -2000)
    move(padel, "Envío Bizum reserva bar", "Ocio")
    month = summary(padel)
    assert cards(month) == (0, 2700, -2700) and waiting(padel) == []
    assert (month.waiting_in, month.waiting_out) == (0, 0)
    shared.unlink(padel, ANA)
    assert waiting(padel) == [ANA] and cards(summary(padel)) == (0, 3700, -3700)


def test_uncategorized_is_not_an_answer(padel):
    move(padel, "Envío Bizum paddle", "Sin categoría")
    assert ANA in waiting(padel)
    move(padel, "Envío Bizum paddle", "Ocio")
    assert ANA not in waiting(padel)
    categories.delete(padel, ids(padel)["Ocio"], move_to=ids(padel)["Sin categoría"])
    assert ANA in waiting(padel)


def test_a_choice_for_a_person_does_not_sort_their_bizums(conn):
    def ana(day, text):
        return Transaction("main", "Main", day, 500, OUT, "ANA FICTICIA", None, text)

    store(conn, [ana("2026-01-02", "TRANSFERENCIA"), ana("2026-01-03", "Envío Bizum cena")])
    categories.assign(conn, 1, ids(conn)["Casa"], whole_merchant=True)
    assert cards(summary(conn)) == (0, 500, -500) and waiting(conn) == [2]
    with pytest.raises(CategoryError, match="por separado"):
        categories.assign(conn, 2, ids(conn)["Casa"], whole_merchant=True)


def test_what_pays_back_a_bizum_waits_with_it(conn):
    store(conn, [txn("2026-01-02", 3000, OUT, "Envío Bizum entradas"), txn("2026-01-03", 1500, IN, "LUIS")])
    shared.link(conn, 2, 1)
    month = summary(conn)
    assert cards(month) == (0, 0, 0) and (month.waiting_in, month.waiting_out) == (1500, 3000)
    assert waiting(conn) == [1]
    move(conn, "Envío Bizum entradas", "Ocio")
    assert cards(summary(conn)) == (0, 1500, -1500)


def test_from_the_bank_they_are_in_one_list_only(conn, tmp_path):
    api = FakeEnableBanking(tmp_path)
    bank.start(conn, api.client(), BANK)
    bank.finish(conn, api.client(), "good-code", api.started["state"])
    api.payments["uid-1"] = [payment("2026-01-02")]
    bank.update(conn, api.client())
    api.payments["uid-1"] += [
        payment("2026-01-03", "7.00", creditor=None, remittance_information=["Envío Bizum pádel"]),
        payment("2026-01-03", "8.00", creditor={"name": "TIENDA"}, merchant_category_code="5411"),
    ]
    conn.execute("UPDATE bank_accounts SET last_updated = '2026-01-03'")
    conn.commit()
    bank.update(conn, api.client())
    assert [(t.description, t.category.name) for t in inbox.new_payments(conn)] == [("TIENDA", "Comida")]
    assert inbox.count(conn) == 1
    assert [t.description for t in inbox.bizums(conn)] == ["Envío Bizum pádel"]


def test_the_likely_expenses_come_first(conn):
    store(conn, [
        txn("2026-01-10", 1000, IN, "Envío Bizum paddle"),
        txn("2026-01-10", 700, OUT, "TOO SMALL PADDLE"),
        txn("2026-01-10", 3000, OUT, "TRASPASO PADDLE"),
        txn("2026-01-10", 1000, OUT, "Envío Bizum reserva paddle"),
        txn("2026-01-09", 5000, OUT, "MERCADONA"),
        txn("2025-12-20", 4000, OUT, "CLUB PADDLE"),
        txn("2025-12-21", 4000, OUT, "FAR AWAY"),
    ])
    refund = shared.refund(conn, 1)
    expenses, _ = shared.expenses_near(conn, refund)
    assert [e.description for e in shared.likely(refund, expenses)] == [
        "CLUB PADDLE", "MERCADONA", "Envío Bizum reserva paddle",
    ]


@pytest.mark.parametrize("description, text, code, expected", [
    ("TIENDA RARA", "", "5411", "Comida"),
    ("TIENDA RARA", "", "9999", "Sin categoría"),
    ("TIENDA RARA", "", "", "Sin categoría"),
    ("NETFLIX", "", "5411", "Suscripciones"),  # a known name says more
    ("TIENDA RARA", "COMPRA BAR", "5411", "Comida"),  # and the code more than a loose word
    ("ANA", "Envío Bizum", "5411", "Sin categoría"),
])
def test_the_kind_of_merchant_the_bank_says(conn, description, text, code, expected):
    known = categories.Categorizer(conn)
    assert known.category_of(description, None, text, code).name == expected


def test_every_merchant_code_leads_to_a_rule_group(conn):
    groups = {row[0] for row in conn.execute("SELECT rule_group FROM rule_targets")}
    assert set(categories.MERCHANT_CODES.values()) <= groups


# Starting again

def test_starting_again_forgets_choices_and_keeps_the_rest(padel, tmp_path):
    categories.create(padel, "Mine", "expense")
    before, listed = summary(padel), categories.all_categories(padel)
    shared.link(padel, ANA, COURT)
    move(padel, "Envío Bizum reserva bar", "Mine")
    move(padel, "CLUB PADDLE NORTE", "Ocio", whole_merchant=True)
    assert categories.choices(padel) == (1, 1, 1)
    categories.start_again(padel, tmp_path / "test.db")
    assert categories.choices(padel) == (0, 0, 0)
    assert summary(padel) == before and categories.all_categories(padel) == listed
    [copy] = (tmp_path / "backups").iterdir()
    assert "before-start-again" in copy.name
    assert sqlite3.connect(copy).execute("SELECT count(*) FROM merchant_categories").fetchone() == (1,)


def test_without_a_copy_nothing_is_forgotten(padel, tmp_path):
    shared.link(padel, ANA, COURT)
    (tmp_path / "backups").write_text("a file, so there can be no folder")
    with pytest.raises(CategoryError, match="No se ha cambiado nada"):
        categories.start_again(padel, tmp_path / "test.db")
    assert categories.choices(padel).links == 1


# In the pages

@pytest.fixture
def client(tmp_path):
    client = TestClient(create_app(tmp_path / "web.db"), base_url="http://localhost")
    client.post("/load", files={"file": ("bank.csv", """date,description,amount,currency,account,reference
2026-01-10,CLUB PADDLE NORTE,-40.00,EUR,Main,1
2026-01-11,Envío Bizum paddle,10.00,EUR,Main,2
2026-01-11,Envío Bizum taxi,10.00,EUR,Main,3
2026-01-12,Envío Bizum reserva bar,-7.00,EUR,Main,4
""")})
    return client


def test_reviewing_in_the_pages(client):
    page = client.get("/dashboard?month=2026-01").text
    assert "3 bizums por revisar" in page and "20,00\xa0€ recibidos y 7,00\xa0€ enviados" in page
    assert re.search(r"Bizums por revisar</th><td>−20,00\xa0€</td><td>−7,00\xa0€</td>", page)
    assert "20,00\xa0€ recibidos y 7,00\xa0€ enviados" in client.get("/analytics?month=2026-01").text
    page = client.get("/bizums").text
    assert page.count('value="payment"') == 3 and 'value="merchant"' not in page
    assert 'href="/pays-back/2?back=bizums"' in page
    response = client.post("/pays-back/2", data={"expense_id": 1, "back": "bizums"}, follow_redirects=False)
    assert response.headers["location"] == "/bizums#t3"  # the nearest one left
    leisure = re.search(r'<option value="(\d+)">Ocio</option>', page)[1]
    for payment_id in (3, 4):
        client.post("/assign", data={
            "transaction_id": payment_id, "category_id": leisure, "applies_to": "payment", "back": "bizums",
        })
    assert "No hay bizums por revisar" in client.get("/bizums").text
    assert "izums por revisar" not in client.get("/dashboard?month=2026-01").text


def test_starting_again_in_the_pages(client, tmp_path):
    assert "/start-again" not in client.get("/categories").text  # nothing to forget
    client.post("/pays-back/2", data={"expense_id": 1, "month": "2026-01"})
    assert "0 movimientos y 0 comercios, y 1 enlace " in client.get("/categories").text
    page = client.post("/start-again", data={"month": "2026-01"}).text
    assert "Has empezado de cero" in page and "3 bizums por revisar" in page
    client.post("/pays-back/2", data={"expense_id": 1, "month": "2026-01"})
    for copy in (tmp_path / "backups").iterdir():
        copy.unlink()
    (tmp_path / "backups").rmdir()
    (tmp_path / "backups").write_text("no folder")
    response = client.post("/start-again", data={"month": "2026-01"})
    assert response.status_code == 400 and "No se ha cambiado nada" in response.text
    conn = db.connect(tmp_path / "web.db")
    assert categories.choices(conn).links == 1
    conn.close()
