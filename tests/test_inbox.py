"""New payments, waiting for the user to confirm or change their category."""

from datetime import date, timedelta

import pytest

from finances import bank, categories, inbox
from tests.fake_enable_banking import BANK, FakeEnableBanking, payment

TODAY = str(date.today())


@pytest.fixture
def api(tmp_path, conn):
    api = FakeEnableBanking(tmp_path)
    connect(conn, api)
    api.payments["uid-1"] = [shop("OLD", 9)]
    bank.update(conn, api.client())
    return api


def connect(conn, api):
    bank.start(conn, api.client(), BANK)
    bank.finish(conn, api.client(), "good-code", api.started["state"])


def shop(name, days_ago=0, **changes):
    return payment(str(date.today() - timedelta(days=days_ago)), reference=name, creditor={"name": name}) | changes


def bring(conn, api, *payments):
    api.payments["uid-1"] += payments
    bank.update(conn, api.client())
    return waiting(conn)


def waiting(conn):
    return [t.description for t in inbox.new_payments(conn)]


def choose(conn, description, name, whole_merchant):
    row = conn.execute("SELECT id FROM transactions WHERE description = ?", (description,)).fetchone()
    category = next(c.id for c in categories.all_categories(conn) if c.name == name)
    categories.assign(conn, row["id"], category, whole_merchant)


def test_the_first_load_is_history_not_news(conn, api):
    assert waiting(conn) == []


def test_new_payments_wait_with_a_suggestion(conn, api):
    assert bring(conn, api, shop("MERCADONA"), shop("KIOSCO", 1)) == ["MERCADONA", "KIOSCO"]
    assert [t.category.name for t in inbox.new_payments(conn)] == ["Food", "Uncategorized"]
    bank.update(conn, api.client())
    assert inbox.count(conn) == 2  # the same ones


def test_choosing_ends_the_wait(conn, api):
    bring(conn, api, shop("KIOSCO SOL 1"), shop("KIOSCO SOL 2"), shop("LIDL"))
    choose(conn, "LIDL", "Food", whole_merchant=False)
    assert waiting(conn) == ["KIOSCO SOL 2", "KIOSCO SOL 1"]
    choose(conn, "KIOSCO SOL 1", "Leisure", whole_merchant=True)
    assert waiting(conn) == []


def test_a_merchant_already_chosen_does_not_ask_again(conn, api):
    bring(conn, api, shop("KIOSCO 1"))
    choose(conn, "KIOSCO 1", "Leisure", whole_merchant=True)
    assert bring(conn, api, shop("KIOSCO 2")) == []


def test_confirming_the_suggestions_leaves_uncategorized_and_later_ones(conn, api):
    bring(conn, api, shop("LIDL"), shop("KIOSCO"))
    seen = max(t.id for t in inbox.new_payments(conn))
    bring(conn, api, shop("ZARA"))
    inbox.confirm(conn, up_to=seen)
    assert waiting(conn) == ["ZARA", "KIOSCO"]


def test_connecting_again_keeps_bringing_news_but_not_older_history(conn, api):
    connect(conn, api)
    assert bring(conn, api, shop("ANCIENT", 200), shop("LIDL")) == ["LIDL"]
