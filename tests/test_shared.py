"""Expenses that someone pays back in part. The figures are worked out by hand."""

import re

import pytest
from fastapi.testclient import TestClient

from finances import bank, categories, db, inbox, shared
from finances.review import to_review
from finances.summary import month_summary
from finances.sync import store
from finances.web import create_app
from tests.fake_enable_banking import BANK, FakeEnableBanking, payment
from tests.test_totals import IN, OUT, assert_it_adds_up, txn

DINNER, ANA, LUIS, EVA = 1, 2, 3, 4


@pytest.fixture
def dinner(conn):
    store(conn, [
        txn("2026-01-10", 4000, OUT, "RESTAURANTE SOL"),
        txn("2026-01-11", 2000, IN, "ANA FICTICIA"),
    ])
    return conn


def january(conn, month="2026-01"):
    summary = month_summary(conn, month)
    assert_it_adds_up(summary)
    return summary


def figures(summary):
    return summary.income, summary.expenses, summary.balance


def shown(conn, transaction_id, month="2026-01"):
    return next(t for t in january(conn, month).transactions if t.id == transaction_id)


def category_id(conn, name):
    return next(c.id for c in categories.all_categories(conn) if c.name == name)


def test_half_of_a_dinner(dinner):
    assert figures(january(dinner)) == (2000, 4000, -2000)
    assert ANA in to_review(dinner, "2026-01", january(dinner).transactions)
    shared.link(dinner, ANA, DINNER)
    month = january(dinner)
    assert figures(month) == (0, 2000, -2000)
    assert month.expenses_by_category == [("Comer fuera", 2000)]
    assert (month.money_in, month.money_out) == (2000, 4000)
    assert month.set_off_by_category == [("Comer fuera", 2000)]
    assert to_review(dinner, "2026-01", month.transactions) == {}
    expense, refund = shown(dinner, DINNER), shown(dinner, ANA)
    assert (expense.signed_cents, expense.share, [r.id for r in expense.paid_back]) == (-4000, 2000, [ANA])
    assert (refund.signed_cents, refund.pays_back.id, refund.category.name) == (2000, DINNER, "Comer fuera")


def test_three_friends(conn):
    store(conn, [txn("2026-01-10", 4000, OUT, "RESTAURANTE SOL")] + [
        txn("2026-01-11", 1000, IN, f"{name} FICTICIA") for name in ("ANA", "LUIS", "EVA")
    ])
    for refund in (ANA, LUIS, EVA):
        shared.link(conn, refund, DINNER)
    assert figures(january(conn)) == (0, 1000, -1000)
    assert shown(conn, DINNER).share == 1000


def test_more_than_the_expense_is_refused(conn):
    store(conn, [
        txn("2026-01-10", 4000, OUT, "RESTAURANTE SOL"), txn("2026-01-11", 2500, IN, "ANA FICTICIA"),
        txn("2026-01-11", 1501, IN, "LUIS FICTICIO"), txn("2026-01-11", 1500, IN, "EVA FICTICIA"),
    ])
    shared.link(conn, ANA, DINNER)
    with pytest.raises(shared.SharedError, match="15,01\xa0€ es más de lo que falta por devolver de ese gasto: 15,00\xa0€"):
        shared.link(conn, LUIS, DINNER)
    assert shown(conn, LUIS).pays_back is None
    shared.link(conn, EVA, DINNER)  # exactly the rest
    assert shown(conn, DINNER).share == 0
    shared.link(conn, EVA, DINNER)  # again: its own money doesn't count twice
    assert figures(january(conn)) == (1501, 0, 1501)


def test_only_money_in_pays_back_only_money_out(dinner):
    for refund, expense in ((DINNER, DINNER), (ANA, ANA), (99, DINNER), (ANA, 99), (DINNER, ANA)):
        with pytest.raises(shared.SharedError):
            shared.link(dinner, refund, expense)
    assert figures(january(dinner)) == (2000, 4000, -2000)


def test_a_refund_pays_only_one_expense(dinner):
    store(dinner, [txn("2026-01-09", 3000, OUT, "TAXI")])
    shared.link(dinner, ANA, DINNER)
    shared.link(dinner, ANA, 3)
    assert shown(dinner, DINNER).paid_back == () and shown(dinner, 3).share == 1000
    assert january(dinner).expenses_by_category == [("Comer fuera", 4000), ("Transporte", 1000)]


def test_unlinking_leaves_everything_as_it_was(dinner):
    categories.assign(dinner, ANA, category_id(dinner, "Otros ingresos"), whole_merchant=False)
    before = january(dinner)
    shared.link(dinner, ANA, DINNER)
    assert figures(january(dinner)) == (0, 2000, -2000)
    shared.unlink(dinner, ANA)
    assert january(dinner) == before


def test_follows_the_category_of_the_expense(dinner):
    shared.link(dinner, ANA, DINNER)
    leisure = category_id(dinner, "Ocio")
    categories.assign(dinner, DINNER, leisure, whole_merchant=True)
    assert january(dinner).expenses_by_category == [("Ocio", 2000)]
    categories.delete(dinner, leisure, category_id(dinner, "Viajes"))
    assert january(dinner).expenses_by_category == [("Viajes", 2000)]
    assert shown(dinner, ANA).category.name == "Viajes"


def test_an_expense_without_a_category(dinner):
    shared.link(dinner, ANA, DINNER)
    categories.assign(dinner, DINNER, category_id(dinner, "Sin categoría"), whole_merchant=False)
    month = january(dinner)
    assert figures(month) == (0, 2000, -2000)  # still not income
    assert month.set_off_by_category == [("Sin categoría", 2000)]
    assert list(to_review(dinner, "2026-01", month.transactions)) == [DINNER]


def test_an_expense_that_is_not_counted(dinner):
    shared.link(dinner, ANA, DINNER)
    categories.assign(dinner, DINNER, category_id(dinner, "Traspasos"), whole_merchant=False)
    month = january(dinner)
    assert figures(month) == (0, 0, 0)
    assert (month.not_counted_in, month.not_counted_out) == (2000, 4000)


def test_an_expense_in_an_income_category(dinner):
    shared.link(dinner, ANA, DINNER)
    categories.assign(dinner, DINNER, category_id(dinner, "Nómina"), whole_merchant=False)
    assert figures(january(dinner)) == (-2000, 0, -2000)


def test_choosing_a_category_only_for_the_refund_unlinks_it(dinner):
    shared.link(dinner, ANA, DINNER)
    categories.assign(dinner, ANA, category_id(dinner, "Otros ingresos"), whole_merchant=False)
    assert shown(dinner, ANA).pays_back is None and shown(dinner, DINNER).paid_back == ()
    assert figures(january(dinner)) == (2000, 4000, -2000)


@pytest.mark.parametrize("chosen_from", [ANA, 3])
def test_choosing_for_the_merchant_leaves_the_linked_ones(dinner, chosen_from):
    store(dinner, [txn("2026-01-12", 700, IN, "ANA FICTICIA")])
    shared.link(dinner, ANA, DINNER)
    categories.assign(dinner, chosen_from, category_id(dinner, "Otros ingresos"), whole_merchant=True)
    assert shown(dinner, ANA).category.name == "Comer fuera"
    assert shown(dinner, 3).category.name == "Otros ingresos"
    assert figures(january(dinner)) == (700, 2000, -1300)


def test_each_one_counts_in_its_own_month(conn):
    store(conn, [txn("2026-01-30", 4000, OUT, "RESTAURANTE SOL"), txn("2026-02-02", 2000, IN, "ANA FICTICIA")])
    shared.link(conn, ANA, DINNER)
    assert figures(january(conn)) == (0, 4000, -4000)
    assert figures(january(conn, "2026-02")) == (0, -2000, 2000)
    assert shown(conn, DINNER).share == 2000


def test_a_refund_in_another_account_is_not_a_possible_transfer(conn):
    store(conn, [txn("2026-01-10", 4000, OUT, "RESTAURANTE SOL"), txn("2026-01-11", 4000, IN, "ANA", "savings")])
    assert set(to_review(conn, "2026-01", january(conn).transactions)) == {DINNER, ANA}
    shared.link(conn, ANA, DINNER)
    assert to_review(conn, "2026-01", january(conn).transactions) == {}


def test_updating_the_bank_keeps_the_links(conn, tmp_path):
    api = FakeEnableBanking(tmp_path)
    bank.start(conn, api.client(), BANK)
    bank.finish(conn, api.client(), "good-code", api.started["state"])
    out = payment("2026-01-10", "40.00", creditor={"name": "RESTAURANTE SOL"})
    back = payment("2026-01-11", "20.00", credit_debit_indicator="CRDT", debtor={"name": "ANA"})
    early = payment("2026-01-02", "1.00")
    api.payments["uid-1"] = [early, out, back]
    bank.update(conn, api.client())
    conn.execute("UPDATE transactions SET is_new = 1")
    conn.execute("UPDATE bank_accounts SET last_updated = '2026-01-12'")  # so the next one covers January again
    conn.commit()
    ids = {t.description: t.id for t in january(conn).transactions}
    shared.link(conn, ids["ANA"], ids["RESTAURANTE SOL"])
    assert [t.description for t in inbox.new_payments(conn)] == ["RESTAURANTE SOL", "KIOSCO"]
    # The bank corrects a date and a text, and sends something else.
    api.payments["uid-1"] = [
        early, out | {"booking_date": "2026-01-12"}, back | {"remittance_information": ["CENA"]},
        payment("2026-01-13", "5.00"),
    ]
    bank.update(conn, api.client())
    month = january(conn)
    assert len(month.transactions) == 4 and figures(month) == (0, 2600, -2600)
    assert shown(conn, ids["RESTAURANTE SOL"]).share == 2000


def test_the_bank_data_is_never_changed(dinner):
    def bank_data():
        return [tuple(row) for row in dinner.execute(
            "SELECT id, account, account_name, booking_date, cents, direction, description, reference,"
            " payment_text FROM transactions"
        )]

    before = bank_data()
    shared.link(dinner, ANA, DINNER)
    shared.unlink(dinner, ANA)
    assert bank_data() == before


# In the pages

PAYMENTS = """date,description,amount,currency,account,reference
2026-03-10,ANA FICTICIA,20.00,EUR,Main,1
2026-03-18,TOO LATE,-90.00,EUR,Main,2
2026-03-17,LAST DAY,-90.00,EUR,Main,3
2026-03-09,RESTAURANTE SOL,-40.00,EUR,Main,4
2026-03-09,COFFEE,-1.50,EUR,Main,5
2026-01-09,FIRST DAY,-90.00,EUR,Main,6
2026-01-08,TOO OLD,-90.00,EUR,Main,7
2026-03-09,LUIS FICTICIO,20.01,EUR,Main,8
"""


@pytest.fixture
def client(tmp_path):
    client = TestClient(create_app(tmp_path / "web.db"), base_url="http://localhost")
    client.post("/load", files={"file": ("bank.csv", PAYMENTS)})
    return client


def listed(page):
    return re.findall(r'<span class="description">(.*?)</span>', page)


def row(page, transaction_id):
    text = re.search(rf'<li class="transaction" id="t{transaction_id}">.*?</details>', page, re.S)[0]
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text))


def test_choosing_the_expense_in_the_page(client):
    page = client.get("/dashboard?month=2026-03&show=review").text
    links = re.findall(r'<a [^>]*href="([^"]*)"[^>]*>Enlazar con un gasto</a>', page)
    assert links == ["/pays-back/1?month=2026-03&amp;show=review", "/pays-back/8?month=2026-03&amp;show=review"]
    page = client.get(links[0].replace("&amp;", "&")).text
    # The likely ones first, then the rest from newest to oldest.
    assert listed(page) == ["RESTAURANTE SOL", "LAST DAY", "COFFEE", "FIRST DAY"]
    assert page.index("Los más probables") < page.index("RESTAURANTE") < page.index("Otros gastos") < page.index("COFFEE")
    assert "40,00\xa0€ por devolver" in page and "1,50\xa0€ por devolver" in page
    # Too small for this refund, so it can't be chosen.
    assert re.findall(r'name="expense_id" value="(\d+)"', page) == ["4", "3", "6"]
    assert "se descontará de marzo de 2026" in page
    older = re.search(r'<a href="([^"]*)">Ver gastos más antiguos</a>', page)[1].replace("&amp;", "&")
    page = client.get(older).text
    assert listed(page) == ["RESTAURANTE SOL", "LAST DAY", "COFFEE", "FIRST DAY", "TOO OLD"]
    assert "Ver gastos" not in page

    client.post("/pays-back/1", data={"expense_id": 4, "month": "2026-03"})
    page = client.get("/dashboard?month=2026-03").text
    assert "Tu parte: 20,00 €" in row(page, 4) and "−40,00 €" in row(page, 4)
    assert "ANA FICTICIA" in row(page, 4) and "Desenlazar" in row(page, 4)
    assert "Enlazado con RESTAURANTE SOL" in row(page, 1) and "Comer fuera" in row(page, 1)
    assert " cuenta en " not in page  # the same month
    assert "por revisar" in page and "ANA FICTICIA" not in client.get("/dashboard?month=2026-03&show=review").text

    response = client.post("/pays-back/8", data={"expense_id": 4, "month": "2026-03"})
    assert response.status_code == 400 and "20,01\xa0€ es más de lo que falta por devolver de ese gasto: 20,00\xa0€" in response.text
    assert "20,00\xa0€ por devolver" in response.text

    client.post("/pays-back/1/undo", data={"transaction_id": 4, "month": "2026-03"})
    assert "Tu parte" not in client.get("/dashboard?month=2026-03").text


def test_different_months_are_explained(client):
    client.post("/pays-back/1", data={"expense_id": 6, "month": "2026-03"})
    assert "Este dinero cuenta en marzo de 2026" in row(client.get("/dashboard?month=2026-03").text, 1)
    assert "ANA FICTICIA cuenta en marzo de 2026" in row(client.get("/dashboard?month=2026-01").text, 6)


def test_no_difference_of_months_no_warning(client):
    client.post("/load", files={"file": ("a.csv", """date,description,amount,currency,account,reference
2025-06-10,EVA FICTICIA,5.00,EUR,Main,a
2025-06-09,TAXI,-9.00,EUR,Main,b
""")})
    page = client.get("/pays-back/9").text
    assert listed(page) == ["TAXI"] and "se descontará" not in page


@pytest.mark.parametrize("path", ["/pays-back/99", "/pays-back/3"])
def test_only_money_in_has_this_page(client, path):
    assert client.get(path).status_code == 400


def test_without_expenses(client):
    client.post("/load", files={"file": ("a.csv", """date,description,amount,currency,account,reference
2020-06-10,EVA FICTICIA,5.00,EUR,Main,a
""")})
    assert "No hay gastos" in client.get("/pays-back/9").text


def test_from_the_new_payments(client, tmp_path):
    conn = db.connect(tmp_path / "web.db")
    conn.execute("UPDATE transactions SET is_new = 1 WHERE id IN (1, 4)")
    conn.commit()
    conn.close()
    assert 'href="/pays-back/1?back=new"' in client.get("/new").text
    page = client.get("/pays-back/1?back=new").text
    assert 'href="/new#t1">Cancelar</a>' in page and '<input type="hidden" name="back" value="new">' in page
    response = client.post("/pays-back/1", data={"expense_id": 4, "back": "new"}, follow_redirects=False)
    assert response.headers["location"] == "/new#t4"
    assert listed(client.get("/new").text) == ["RESTAURANTE SOL"]
