import re
from datetime import date

import pytest
from fastapi.testclient import TestClient

from finances.importers import parse_csv
from finances.sample import sample_csv
from finances.web import create_app

HEADER = "date,description,amount,currency,account,reference\n"


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "web.db"), base_url="http://localhost")


def load(client, text, name="bank.csv"):
    return client.post("/load", files={"file": (name, text)})


def test_load_twice_correct_and_see_the_month(client):
    data = HEADER + (
        "2026-01-05,TALLER SOL 1,-12.30,EUR,Main,r1\n"
        "2026-01-06,TALLER SOL 2,-7.70,EUR,Main,r2\n"
        "2026-01-07,NOMINA ACME,1500.00,EUR,Main,r3\n"
    )
    assert "3 new" in load(client, data).text
    assert "0 new" in load(client, data).text

    page = client.get("/?month=2026-01").text
    assert page.count('<li class="transaction"') == 3
    assert "€1,500.00" in page and "€20.00" in page and "€1,480.00" in page

    ids = re.findall(r'name="transaction_id" value="(\d+)"', page)
    client.post("/category", data={"transaction_id": ids[-1], "category": "Transport", "month": "2026-01"})
    page = client.get("/?month=2026-01").text
    assert page.count('<span class="category">Transport</span>') == 2


def test_opens_on_the_current_month_and_sample_has_no_duplicates(client):
    assert "Load" in client.get("/").text
    client.post("/load-sample")
    assert "0 new" in client.post("/load-sample").text
    assert date.today().strftime("%B %Y") in client.get("/").text


def test_sample_grows_without_changing():
    early = parse_csv(sample_csv(date(2026, 3, 10))).transactions
    later = parse_csv(sample_csv(date(2026, 3, 28))).transactions
    assert set(early) < set(later)
    assert max(t.booking_date for t in later) <= "2026-03-28"
    assert parse_csv(sample_csv(date(2026, 3, 1))).transactions


def test_bad_file_loads_nothing_and_says_why(client):
    response = load(client, HEADER + "2026-01-05,OK,-1.00,EUR,Main,\n2026-01-05,BAD,oops,EUR,Main,\n")
    assert response.status_code == 400 and "Line 3" in response.text
    assert '<li class="transaction"' not in client.get("/?month=2026-01").text


def test_no_file_and_too_big(client):
    assert client.post("/load").status_code == 400
    assert load(client, "x" * (5 * 1024 * 1024 + 1)).status_code == 400


def test_bank_text_is_never_run_as_html(client):
    load(client, HEADER + "2026-01-05,<script>alert(1)</script>,-1.00,EUR,Main,\n")
    page = client.get("/?month=2026-01").text
    assert "<script>" not in page and "&lt;script&gt;" in page


@pytest.mark.parametrize("month", ["", "2026-13", "0000-01", "nope", "2026-1"])
def test_odd_month_falls_back_to_the_current_one(client, month):
    response = client.get("/", params={"month": month})
    assert response.status_code == 200 and date.today().strftime("%B %Y") in response.text


def test_bad_corrections_are_refused(client):
    load(client, HEADER + "2026-01-05,SHOP,-1.00,EUR,Main,\n")
    for data in ({"transaction_id": 999, "category": "Food"}, {"transaction_id": 1, "category": "Nope"}):
        assert client.post("/category", data=data).status_code == 400


def test_other_websites_cannot_send_changes(client):
    for origin in ("https://evil.example", "null"):
        assert client.post("/load-sample", headers={"Origin": origin}).status_code == 403
    assert client.post("/load-sample", headers={"Origin": "http://localhost"}).status_code == 200


def test_without_a_password_only_this_computer_is_served(client):
    assert client.get("/", headers={"Host": "192.168.1.5:8000"}).status_code == 400


def test_password_protects_every_page(tmp_path):
    client = TestClient(create_app(tmp_path / "web.db", password="s3cret"))
    for path in ("/", "/load", "/static/style.css"):
        assert client.get(path).status_code == 401
        assert client.get(path, auth=("me", "wrong")).status_code == 401
        assert client.get(path, auth=("me", "s3cret")).status_code == 200
    assert client.get("/", headers={"Authorization": "Basic %%%"}).status_code == 401
