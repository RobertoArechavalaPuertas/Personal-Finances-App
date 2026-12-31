"""After choosing a category, the list stays where the user was."""

import re

import pytest
from fastapi.testclient import TestClient

from finances import db
from finances.web import create_app

# Newest first: E, D2, C, D1, A. They are Uncategorized, so all of them are to review.
PAYMENTS = """date,description,amount,currency,account,reference
2026-01-01,AAA,-1.00,EUR,Main,1
2026-01-02,DDD 1,-2.00,EUR,Main,2
2026-01-03,CCC,-3.00,EUR,Main,3
2026-01-04,DDD 2,-4.00,EUR,Main,4
2026-01-05,EEE,-5.00,EUR,Main,5
"""
A, D1, C, D2, E = range(1, 6)


@pytest.fixture
def path(tmp_path):
    return tmp_path / "web.db"


@pytest.fixture
def client(path):
    client = TestClient(create_app(path), base_url="http://localhost")
    client.post("/load", files={"file": ("bank.csv", PAYMENTS)})
    conn = db.connect(path)
    conn.execute("UPDATE transactions SET is_new = 1")
    conn.commit()
    conn.close()
    return client


def category_id(client, name):
    return re.search(rf'<option value="(\d+)"(?: selected)?>{name}</option>', client.get("/categories").text)[1]


def lists(client):
    """How each list is asked for, and its address without the place."""
    none = category_id(client, "Sin categoría")
    return {
        "review": ({"month": "2026-01", "show": "review"}, "/dashboard?month=2026-01&show=review"),
        "category": ({"month": "2026-01", "category": none}, f"/dashboard?month=2026-01&category={none}"),
        "new": ({"back": "new"}, "/new"),
    }


def move(client, sent, transaction_id, applies_to="payment", category="Comida"):
    response = client.post("/assign", data=sent | {
        "transaction_id": transaction_id, "category_id": category_id(client, category), "applies_to": applies_to,
    }, follow_redirects=False)
    assert response.status_code == 303
    address, _, place = response.headers["location"].partition("#")
    page = client.get(address).text
    assert place in ("", "transactions") or f'id="{place}"' in page
    return address, place


@pytest.mark.parametrize("name", ["review", "category", "new"])
@pytest.mark.parametrize("moved, applies_to, place", [
    (E, "payment", D2),  # the first: the next one
    (C, "payment", D1),  # in the middle: the next one
    (A, "payment", D1),  # the last: the one before
    (D2, "merchant", C),  # the other one of this merchant is further down
    (D1, "merchant", A),  # and here further up
])
def test_goes_to_the_next_one_that_is_left(client, name, moved, applies_to, place):
    sent, address = lists(client)[name]
    assert move(client, sent, moved, applies_to) == (address, f"t{place}")


@pytest.mark.parametrize("name", ["review", "category", "new"])
def test_skips_the_neighbours_that_also_left(client, name):
    sent, address = lists(client)[name]
    move(client, sent, C)
    move(client, sent, A)
    # Left: E, D2, D1. Both D leave at once, and they were the last ones.
    assert move(client, sent, D2, "merchant") == (address, f"t{E}")


@pytest.mark.parametrize("name, place", [("review", "transactions"), ("category", "transactions"), ("new", "")])
def test_when_the_only_one_leaves(client, name, place):
    sent, address = lists(client)[name]
    for one in (A, D1, C, D2):
        move(client, sent, one)
    assert move(client, sent, E) == (address, place)


def test_stays_on_a_payment_that_is_still_listed(client):
    sent, address = lists(client)["category"]
    assert move(client, {"month": "2026-01"}, C) == ("/dashboard?month=2026-01", f"t{C}")
    assert move(client, sent, D1, category="Sin categoría") == (address, f"t{D1}")
    # Uncategorized by hand is still to review.
    sent, address = lists(client)["review"]
    assert move(client, sent, D1, category="Sin categoría") == (address, f"t{D1}")


def test_an_old_page_goes_to_the_list(client):
    sent, address = lists(client)["review"]
    move(client, sent, C)
    assert move(client, sent, C, category="Casa") == (address, "transactions")


def test_nothing_opens_by_itself(client):
    assert "<details open" not in client.get("/new").text


def test_the_place_is_kept_when_linking_and_unlinking(client):
    client.post("/load", files={"file": ("in.csv", """date,description,amount,currency,account,reference
2026-01-04,ANA FICTICIA,1.00,EUR,Main,9
""")})
    refund = 6
    sent, address = lists(client)["review"]
    # On its day, the refund goes before D2.
    response = client.post(f"/pays-back/{refund}", data=sent | {"expense_id": C}, follow_redirects=False)
    assert response.headers["location"] == f"{address}#t{D2}"
    everything = {"month": "2026-01"}
    response = client.post(
        f"/pays-back/{refund}/undo", data=everything | {"transaction_id": C}, follow_redirects=False
    )
    assert response.headers["location"] == f"/dashboard?month=2026-01#t{C}"
