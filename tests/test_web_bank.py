import json
from datetime import date

import pytest
from fastapi.testclient import TestClient

from finances.enable_banking import EnableBankingError
from finances.web import create_app
from tests.fake_enable_banking import BANK, CALLBACK, FakeEnableBanking, payment


@pytest.fixture
def api(tmp_path):
    return FakeEnableBanking(tmp_path)


@pytest.fixture
def client(tmp_path, api):
    app = create_app(tmp_path / "web.db", open_bank_client=api.client)
    return TestClient(app, base_url="http://localhost:8000")


def start(client, api):
    page = client.post("/bank/connect", data={"bank": BANK}).text
    assert 'href="https://auth.enablebanking.com/start"' in page
    return f"{CALLBACK}?state={api.started['state']}&code=good-code"


def test_connect_update_and_see_the_month(client, api):
    assert BANK in client.get("/bank/new").text
    page = client.get(start(client, api)).text
    assert "Nómina" in page and "Never updated" in page
    api.payments["uid-1"] = [payment(str(date.today()))]
    assert "1 new" in client.post("/bank/update").text
    assert "0 new" in client.post("/bank/update").text
    assert "KIOSCO" in client.get("/dashboard").text
    assert "Nómina" not in client.post("/bank/disconnect", data={"bank": BANK}).text


def test_paste_the_address_when_the_bank_cannot_return(client, api):
    address = start(client, api).replace("http://localhost:8000", "https://localhost")
    assert "Nómina" in client.post("/bank/finish", data={"address": f"  {address}\n"}).text


@pytest.mark.parametrize("address", ["", "hello", "https://[", CALLBACK, CALLBACK + "?state=x&code=good-code"])
def test_bad_pasted_addresses(client, address):
    response = client.post("/bank/finish", data={"address": address})
    assert response.status_code == 400 and 'role="alert"' in response.text


def test_refusing_at_the_bank_is_explained_safely(client, api):
    start(client, api)
    response = client.get("/bank/callback", params={"error": "<b>access_denied"})
    assert response.status_code == 400
    assert "&lt;b&gt;access_denied" in response.text


def test_api_problems_are_shown(client, api):
    api.errors["/aspsps"] = (401, "UNAUTHORIZED_ACCESS")
    response = client.get("/bank/new")
    assert response.status_code == 502 and "key" in response.text


def test_only_secure_bank_addresses_are_linked(client, api):
    original = api.data
    api.data = lambda request, path: (
        {"url": "javascript:alert(1)"} if path == "/auth" else original(request, path)
    )
    response = client.post("/bank/connect", data={"bank": BANK})
    assert response.status_code == 502 and "javascript:" not in response.text


def test_without_a_key_the_page_says_how_to_add_it(tmp_path):
    def no_key():
        raise EnableBankingError("No key found.")

    client = TestClient(create_app(tmp_path / "web.db", open_bank_client=no_key), base_url="http://localhost")
    page = client.get("/bank")
    assert page.status_code == 200 and "No key found." in page.text and "enablebanking.com" in page.text
    assert client.post("/bank/update").status_code == 502


CSV = "date,description,amount,currency,account,reference\n2026-01-05,KIOSCO,-10.00,EUR,Mine,\n"


def load(client, name="bank.csv", text=CSV):
    return client.post("/load", files={"file": (name, text)})


def test_with_a_bank_only_its_own_format_can_be_loaded(client, api):
    assert "Load sample data" in client.get("/load").text
    client.get(start(client, api))
    page = client.get("/load").text
    assert "would count twice" in page and "Load sample data" not in page and 'accept=".json"' in page
    for response in (load(client), load(client, "BANK.TXT"), client.post("/load-sample")):
        assert response.status_code == 400 and "Nothing was loaded." in response.text
        assert "would count twice" in response.text
    assert "KIOSCO" not in client.get("/dashboard?month=2026-01").text

    export = {"accounts": [{
        "info": {"identification_hash": "hash-1", "details": "Nómina"}, "transactions": [payment("2026-01-05")],
    }]}
    assert "1 new" in load(client, "export.json", json.dumps(export)).text
    # The bank then sends the same payment: it is recognized.
    api.payments["uid-1"] = [payment("2026-01-05")]
    assert "0 new, 1 already there" in client.post("/bank/update").text


def test_files_stay_blocked_while_there_are_payments_from_a_bank(client, api):
    client.get(start(client, api))
    client.post("/bank/disconnect", data={"bank": BANK})
    assert load(client).status_code == 200  # no payments had come yet
    client.post("/bank/connect", data={"bank": BANK, "anyway": "yes"})
    client.get(f"{CALLBACK}?state={api.started['state']}&code=good-code")
    api.payments["uid-1"] = [payment(str(date.today()))]
    client.post("/bank/update")
    client.post("/bank/disconnect", data={"bank": BANK})
    assert load(client).status_code == 400


def test_warns_before_connecting_a_bank_to_payments_from_files(client, api):
    load(client)
    page = client.get("/bank/new").text
    assert "1 payment here comes from a" in page and "Mine" in page and "empty database" in page
    # Checked in the server as well: nothing is started without saying so.
    response = client.post("/bank/connect", data={"bank": BANK})
    assert response.status_code == 409 and "empty database" in response.text and api.started is None
    assert "KIOSCO" in client.get("/dashboard?month=2026-01").text  # nothing is deleted

    client.post("/bank/connect", data={"bank": BANK, "anyway": "yes"})
    page = client.get(f"{CALLBACK}?state={api.started['state']}&code=good-code").text
    assert "Nómina" in page and "will count twice" in page


def test_no_warning_when_the_bank_is_connected_again(client, api):
    client.get(start(client, api))
    api.payments["uid-1"] = [payment(str(date.today()))]
    client.post("/bank/update")
    client.post("/bank/disconnect", data={"bank": BANK})
    assert "empty database" not in client.get("/bank/new").text
    assert "Nómina" in client.get(start(client, api)).text
