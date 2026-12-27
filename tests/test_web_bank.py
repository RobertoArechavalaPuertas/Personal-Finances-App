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
