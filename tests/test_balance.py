"""The money in the account, as the bank says it."""

import re
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from finances import bank, db
from finances.balances import best
from finances.web import create_app
from tests.fake_enable_banking import BANK, FakeEnableBanking, balance, payment


@pytest.fixture
def api(tmp_path):
    return FakeEnableBanking(tmp_path)


def connect(conn, api):
    bank.start(conn, api.client(), BANK)
    bank.finish(conn, api.client(), "good-code", api.started["state"])


def read(conn):
    return [(b.account, b.cents, b.available) for b in bank.balances(conn)]


@pytest.mark.parametrize("items, expected", [
    ([balance("10.00", "ITBD"), balance("12.50", "ITAV"), balance("11.00", "CLAV")], (1250, True)),
    ([balance("10.00", "CLBD"), balance("9.00", "ITBD")], (900, False)),
    ([balance("-3.07", "CLBD")], (-307, False)),
    ([balance("1.00", "ITBD", reference_date="2026-01-01"), balance("2.00", "ITBD", reference_date="2026-01-02")],
     (200, False)),
    # Not how much there is now: another day's, or only informative.
    ([balance("1.00", name) for name in ("PRCD", "OPBD", "OPAV", "FWAV", "INFO", "NOPE")], None),
    ([balance("1.00", "ITAV", balance_amount={"currency": "USD", "amount": "1.00"})], None),
    ([balance("nope", "ITAV"), balance("5", "CLBD")], (500, False)),
    ([], None), ([None, "x", {}, {"balance_type": "ITAV"}, {"balance_type": []}], None),
])
def test_which_balance_is_used(items, expected):
    assert best(items) == expected


def test_permission_includes_the_balance_and_nothing_else(conn, api):
    bank.start(conn, api.client(), BANK)
    assert {k: v for k, v in api.started["access"].items() if k != "valid_until"} == {
        "transactions": True, "balances": True,
    }


def test_an_update_reads_the_balance_of_every_account(conn, api):
    connect(conn, api)
    assert read(conn) == [("Ahorro", None, False), ("Nómina", None, False)]
    api.balances = {"uid-1": [balance("1600.00", "ITAV")], "uid-2": [balance("20.10", "CLBD")]}
    bank.update(conn, api.client())
    assert read(conn) == [("Ahorro", 2010, False), ("Nómina", 160000, True)]
    assert (datetime.now().astimezone() - bank.balances(conn)[0].read_at).total_seconds() < 60


def test_a_problem_with_the_balance_stops_nothing_and_keeps_the_last_one(conn, api):
    connect(conn, api)
    api.balances["uid-1"] = [balance("5.00", "ITAV")]
    bank.update(conn, api.client())
    before = bank.balances(conn)[1]
    api.errors["/accounts/uid-1/balances"] = (429, "ASPSP_RATE_LIMIT_EXCEEDED")
    api.payments["uid-1"] = [payment(str(date.today()))]
    result = bank.update(conn, api.client())[1]
    assert (result.added, result.error) == (1, None) and "límite" in result.balance_error
    assert bank.balances(conn)[1] == before
    del api.errors["/accounts/uid-1/balances"]
    api.balances["uid-1"] = []
    assert "saldo" in bank.update(conn, api.client())[1].balance_error
    assert bank.balances(conn)[1] == before


def test_the_balance_is_not_asked_when_the_payments_fail(conn, api):
    connect(conn, api)
    api.errors["/accounts/uid-1/transactions"] = (429, "ASPSP_RATE_LIMIT_EXCEEDED")
    bank.update(conn, api.client())
    assert "/accounts/uid-1/balances" not in [path for _, path, _ in api.requests]


def test_a_connection_from_before_is_not_asked_and_says_so(tmp_path, api, monkeypatch):
    path = tmp_path / "old.db"
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS", db.MIGRATIONS[:7])
        old = db.connect(path)
    old.executescript("""
        INSERT INTO bank_connections VALUES ('Mock ASPSP', 's', '2999-01-01T00:00:00+00:00');
        INSERT INTO bank_accounts (bank, account, uid, name) VALUES ('Mock ASPSP', 'hash-1', 'uid-1', 'Nómina');
    """)
    old.close()
    conn = db.connect(path)
    assert [r.balance_error for r in bank.update(conn, api.client())] == [None]
    assert [path for _, path, _ in api.requests] == ["/accounts/uid-1/transactions"]
    assert [c.reads_balance for c in bank.connections(conn)] == [False]
    connect(conn, api)
    assert [c.reads_balance for c in bank.connections(conn)] == [True]


@pytest.fixture
def web(tmp_path, api):
    client = TestClient(create_app(tmp_path / "web.db", open_bank_client=api.client), base_url="http://localhost")
    client.post("/bank/connect", data={"bank": BANK})
    client.get(f"/bank/callback?code=good-code&state={api.started['state']}")
    return client


def card(page):
    block = re.search(r'<div class="balance.*?</div>', page, re.S)[0]
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", block)).strip()


def test_the_dashboard_leads_with_the_money_in_the_account(web, api):
    today = str(date.today())
    api.payments["uid-1"] = [payment(today, "30.00")]
    api.balances = {"uid-1": [balance("1600.00", "ITAV")], "uid-2": [balance("0.50", "ITAV")]}
    web.post("/bank/update")
    shown = card(web.get("/dashboard").text)
    assert re.fullmatch(
        r"En tus cuentas 1.600,50 € Disponible, hoy a las? \d\d:\d\d Ahorro: 0,50 € Nómina: 1.600,00 €"
        r" Balance de este mes: −30,00 €", shown)
    # It is today's: another month shows only its own balance.
    assert card(web.get("/dashboard?month=2020-01").text) == "Balance 0,00 €"
    assert "1.600,00\xa0€" in web.get("/bank").text


def test_an_account_without_a_balance_is_named(web, api):
    api.balances = {"uid-1": [balance("7.00", "CLBD")], "uid-2": []}
    page = web.post("/bank/update").text
    assert "El banco no ha dado ningún saldo" in page
    shown = card(web.get("/dashboard").text)
    assert "7,00 €" in shown and "Contable, hoy" in shown and "Sin Ahorro" in shown


def test_without_any_balance_the_card_is_the_month_s(web, api):
    api.balances = {}
    web.post("/bank/update")
    assert card(web.get("/dashboard").text) == "Balance 0,00 €"


def test_an_old_permission_is_explained(tmp_path, web):
    conn = db.connect(tmp_path / "web.db")
    with conn:
        conn.execute("UPDATE bank_connections SET reads_balance = 0")
    conn.close()
    for path in ("/dashboard", "/bank"):
        page = web.get(path).text
        assert "para ver cuánto dinero hay en tu cuenta" in page and 'href="/bank/new"' in page


def test_the_landing_never_shows_it(web, api):
    api.balances = {"uid-1": [balance("1600.00", "ITAV")]}
    web.post("/bank/update")
    assert "1.600" not in web.get("/").text
