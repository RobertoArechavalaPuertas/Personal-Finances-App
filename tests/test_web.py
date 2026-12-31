import re
from datetime import date

import pytest
from fastapi.testclient import TestClient

from finances.dates import month_title
from finances.importers import parse_csv
from finances.sample import sample_csv
from finances.web import create_app

HEADER = "date,description,amount,currency,account,reference\n"


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "web.db"), base_url="http://localhost")


def load(client, text, name="bank.csv"):
    return client.post("/load", files={"file": (name, text)})


def category_id(client, name):
    page = client.get("/categories").text
    return re.search(rf'<option value="(\d+)">{name}</option>', page)[1]


def heading(page):
    return re.sub(r"<[^>]+>", "", re.search(r"<h1.*?</h1>", page)[0])


def assign(client, transaction_id, category, applies_to):
    response = client.post("/assign", data={
        "transaction_id": transaction_id, "category_id": category_id(client, category),
        "applies_to": applies_to, "month": "2026-01",
    })
    assert response.status_code == 200


def shown_categories(client):
    return re.findall(r'<span class="category">(.*?)</span>', client.get("/dashboard?month=2026-01").text)


def test_load_twice_correct_and_see_the_month(client):
    data = HEADER + (
        "2026-01-05,TALLER SOL 1,-12.30,EUR,Main,r1\n"
        "2026-01-06,TALLER SOL 2,-7.70,EUR,Main,r2\n"
        "2026-01-07,NOMINA ACME,1500.00,EUR,Main,r3\n"
    )
    assert "3 nuevos" in load(client, data).text
    assert "0 nuevos" in load(client, data).text

    page = client.get("/dashboard?month=2026-01").text
    assert page.count('<li class="transaction"') == 3
    assert "1.500,00\xa0€" in page and "20,00\xa0€" in page and "1.480,00\xa0€" in page

    ids = re.findall(r'name="transaction_id" value="(\d+)"', page)
    assign(client, ids[-1], "Transporte", "merchant")
    assert shown_categories(client).count("Transporte") == 2
    assign(client, ids[-1], "Casa", "payment")
    assert sorted(shown_categories(client)) == ["Casa", "Nómina", "Transporte"]


def test_opens_on_the_current_month_and_sample_has_no_duplicates(client):
    assert "Cargar datos" in client.get("/dashboard").text
    client.post("/load-sample")
    assert "0 nuevos" in client.post("/load-sample").text
    assert heading(client.get("/dashboard").text) == f"{month_title(date.today())} {date.today().year}"


def test_sample_grows_without_changing():
    early = parse_csv(sample_csv(date(2026, 3, 10))).transactions
    later = parse_csv(sample_csv(date(2026, 3, 28))).transactions
    assert set(early) < set(later)
    assert max(t.booking_date for t in later) <= "2026-03-28"
    assert parse_csv(sample_csv(date(2026, 3, 1))).transactions


def test_bad_file_loads_nothing_and_says_why(client):
    response = load(client, HEADER + "2026-01-05,OK,-1.00,EUR,Main,\n2026-01-05,BAD,oops,EUR,Main,\n")
    assert response.status_code == 400 and "Línea 3" in response.text
    assert '<li class="transaction"' not in client.get("/dashboard?month=2026-01").text


def test_no_file_and_too_big(client):
    assert client.post("/load").status_code == 400
    assert load(client, "x" * (5 * 1024 * 1024 + 1)).status_code == 400


def test_bank_text_is_never_run_as_html(client):
    load(client, HEADER + "2026-01-05,<script>alert(1)</script>,-1.00,EUR,Main,\n")
    page = client.get("/dashboard?month=2026-01").text
    assert "<script>" not in page and "&lt;script&gt;" in page


@pytest.mark.parametrize("month", ["", "2026-13", "0000-01", "nope", "2026-1"])
def test_odd_month_falls_back_to_the_current_one(client, month):
    response = client.get("/dashboard", params={"month": month})
    assert response.status_code == 200 and heading(response.text) == f"{month_title(date.today())} {date.today().year}"


def test_bad_choices_are_refused(client):
    load(client, HEADER + "2026-01-05,SHOP,-1.00,EUR,Main,\n")
    good = {"transaction_id": 1, "category_id": category_id(client, "Comida"), "applies_to": "payment"}
    for bad in ({"transaction_id": 999}, {"category_id": 999}):
        assert client.post("/assign", data=good | bad).status_code == 400
    assert client.post("/assign", data=good | {"applies_to": "nope"}).status_code == 422
    assert client.post("/assign", data=good).status_code == 200


def test_create_edit_and_delete_a_category(client):
    page = client.post("/categories", data={"name": "Escapadas", "kind": "expense"}).text
    assert "Escapadas" in page
    mine = category_id(client, "Escapadas")
    page = client.post(f"/categories/{mine}", data={"name": "Excursiones & <b>", "kind": "expense"}).text
    assert "Excursiones &amp; &lt;b&gt;" in page and "Escapadas" not in page
    page = client.post(f"/categories/{mine}/delete", data={"move_to": category_id(client, "Viajes")}).text
    assert "Excursiones" not in page


def test_category_problems_are_explained(client):
    response = client.post("/categories", data={"name": "comida", "kind": "expense"})
    assert response.status_code == 400 and "Ya hay" in response.text
    assert client.post("/categories", data={"name": "", "kind": "expense"}).status_code == 400
    assert client.post("/categories/999/delete", data={"move_to": 1}).status_code == 400


def test_other_websites_cannot_send_changes(client):
    for origin in ("https://evil.example", "null"):
        assert client.post("/load-sample", headers={"Origin": origin}).status_code == 403
    assert client.post("/load-sample", headers={"Origin": "http://localhost"}).status_code == 200


def test_without_a_password_only_this_computer_is_served(client):
    assert client.get("/", headers={"Host": "192.168.1.5:8000"}).status_code == 400


def test_password_protects_every_page(tmp_path):
    client = TestClient(create_app(tmp_path / "web.db", password="s3cret"))
    for path in ("/", "/dashboard", "/load", "/static/style.css", "/static/piggy-bank-night.webp"):
        assert client.get(path).status_code == 401
        assert client.get(path, auth=("me", "wrong")).status_code == 401
        assert client.get(path, auth=("me", "s3cret")).status_code == 200
    assert client.get("/", headers={"Authorization": "Basic %%%"}).status_code == 401


def test_an_unknown_page_says_so(client):
    response = client.get("/nope")
    assert response.status_code == 404 and response.text == "Esta página no existe."
