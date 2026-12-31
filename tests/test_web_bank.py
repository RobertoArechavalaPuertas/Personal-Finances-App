import json
import re
from datetime import date

import pytest
from fastapi.testclient import TestClient

from finances.enable_banking import EnableBankingError
from finances.web import create_app
from tests.fake_enable_banking import BANK, CALLBACK, REAL_BANK, FakeEnableBanking, payment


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
    assert "Nómina" in page and "Sin actualizar todavía" in page
    api.payments["uid-1"] = [payment(str(date.today()))]
    assert "1 nuevo" in client.post("/bank/update").text
    assert "0 nuevos" in client.post("/bank/update").text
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
    assert response.status_code == 502 and "clave" in response.text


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
    assert "Cargar datos de ejemplo" in client.get("/load").text
    client.get(start(client, api))
    page = client.get("/load").text
    assert "contaría dos veces" in page and "Cargar datos de ejemplo" not in page and 'accept=".json"' in page
    for response in (load(client), load(client, "BANK.TXT"), client.post("/load-sample")):
        assert response.status_code == 400 and "No se ha cargado nada." in response.text
        assert "contaría dos veces" in response.text
    assert "KIOSCO" not in client.get("/dashboard?month=2026-01").text

    export = {"accounts": [{
        "info": {"identification_hash": "hash-1", "details": "Nómina"}, "transactions": [payment("2026-01-05")],
    }]}
    assert "1 nuevo" in load(client, "export.json", json.dumps(export)).text
    # The bank then sends the same payment: it is recognized.
    api.payments["uid-1"] = [payment("2026-01-05")]
    assert "0 nuevos, 1 ya estaba" in client.post("/bank/update").text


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
    assert "1 movimiento de aquí viene" in page and "Mine" in page and "base de datos vacía" in page
    # Checked in the server as well: nothing is started without saying so.
    response = client.post("/bank/connect", data={"bank": BANK})
    assert response.status_code == 409 and "base de datos vacía" in response.text and api.started is None
    assert "KIOSCO" in client.get("/dashboard?month=2026-01").text  # nothing is deleted

    client.post("/bank/connect", data={"bank": BANK, "anyway": "yes"})
    page = client.get(f"{CALLBACK}?state={api.started['state']}&code=good-code").text
    assert "Nómina" in page and "contarán dos veces" in page


def test_no_warning_when_the_bank_is_connected_again(client, api):
    client.get(start(client, api))
    api.payments["uid-1"] = [payment(str(date.today()))]
    client.post("/bank/update")
    client.post("/bank/disconnect", data={"bank": BANK})
    assert "base de datos vacía" not in client.get("/bank/new").text
    assert "Nómina" in client.get(start(client, api)).text


def test_a_json_file_is_refused_over_payments_from_a_csv(client):
    load(client)
    export = json.dumps({"accounts": [{
        "info": {"identification_hash": "hash-1"}, "transactions": [payment("2026-01-05")],
    }]})
    response = load(client, "export.json", export)
    assert response.status_code == 400 and "No se ha cargado nada." in response.text
    assert "base de datos vacía" in response.text
    assert client.get("/dashboard?month=2026-01").text.count('<li class="transaction"') == 1
    assert load(client).status_code == 200  # more CSV files are fine


def test_a_bank_that_refuses_to_disconnect_can_be_removed_here(client, api):
    client.get(start(client, api))
    assert "Quitar de esta app" not in client.get("/bank").text
    api.errors["/sessions/session-1"] = (403, "ACCESS_DENIED")
    page = client.post("/bank/disconnect", data={"bank": BANK}).text
    assert "Quitar de esta app" in page and "puede seguir abierto hasta el" in page and "Nómina" in page
    page = client.post("/bank/forget", data={"bank": BANK}).text
    assert "Nómina" not in page


def test_says_what_an_update_could_not_bring(client, api):
    client.get(start(client, api))
    api.payments["uid-1"] = [payment(None)]
    assert "1 sin cargar porque no tiene fecha" in client.post("/bank/update").text


def test_the_text_of_a_payment_can_be_read(client, api):
    client.get(start(client, api))
    api.payments["uid-1"] = [payment(str(date.today()), remittance_information=["Cena <b>"])]
    client.post("/bank/update")
    assert "Cena &lt;b&gt;" in client.get("/dashboard").text


def test_with_both_origins_nothing_more_can_be_loaded(client, api):
    load(client)
    client.post("/bank/connect", data={"bank": BANK, "anyway": "yes"})
    client.get(f"{CALLBACK}?state={api.started['state']}&code=good-code")
    page = client.get("/load").text
    assert "Tampoco se pueden cargar" in page and 'type="file"' not in page


def connect_real(client, api):
    api.environment = "PRODUCTION"
    client.post("/bank/connect", data={"bank": REAL_BANK})
    return client.get(f"{CALLBACK}?state={api.started['state']}&code=good-code").text


def test_a_real_bank_blocks_every_file(client, api):
    assert "Nómina" in connect_real(client, api)
    page = client.get("/load").text
    assert "tu banco real" in page and 'type="file"' not in page and "Cargar datos de ejemplo" not in page
    export = json.dumps({"accounts": [{
        "info": {"identification_hash": "hash-1"}, "transactions": [payment("2026-01-05")],
    }]})
    for response in (load(client), load(client, "a.json", export), client.post("/load-sample")):
        assert response.status_code == 400 and "No se ha cargado nada." in response.text


def test_a_real_bank_is_refused_over_the_wifi(tmp_path, api):
    client = TestClient(
        create_app(tmp_path / "phone.db", "secret", api.client), base_url="http://192.168.1.2:8000",
        headers={"authorization": "Basic bWU6c2VjcmV0"},
    )
    api.environment = "PRODUCTION"
    assert "--phone" in client.post("/bank/connect", data={"bank": REAL_BANK}).text and api.started is None


def test_a_real_application_without_linked_accounts_is_explained(client, api):
    original = api.data
    api.data = lambda request, path: (
        original(request, path) | {"accounts": []} if path == "/sessions" else original(request, path)
    )
    assert "Activate by linking accounts" in connect_real(client, api)


def test_classify_new_payments(client, api):
    client.get(start(client, api))
    api.payments["uid-1"] = [payment(str(date.today()), "1.00", creditor={"name": "OLD"})]
    client.post("/bank/update")
    assert "por clasificar" not in client.get("/dashboard").text
    assert "No hay nada nuevo por clasificar." in client.get("/new").text

    api.payments["uid-1"] += [
        payment(str(date.today()), "2.00", creditor={"name": "LIDL"}),
        payment(str(date.today()), "3.00", creditor={"name": "KIOSCO"}),
    ]
    assert 'href="/new"' in client.post("/bank/update").text
    # In any month: it is about payments, not about the month on screen.
    assert '<a href="/new">2 movimientos nuevos por clasificar</a>' in client.get("/dashboard?month=2020-01").text
    page = client.get("/new").text
    assert re.findall(r'<span class="description">(.*?)</span>', page) == ["KIOSCO", "LIDL"]
    assert 'aria-current="page"' in page and "Resumen" in page

    form = re.search(r'<form method="post" action="/assign">.*?</form>', page, re.S)[0]
    sent = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', form))
    leisure = re.search(r'<option value="(\d+)"[^>]*>Ocio</option>', form)[1]
    response = client.post(
        "/assign", data=sent | {"category_id": leisure, "applies_to": "payment"}, follow_redirects=False
    )
    assert response.headers["location"] == "/new#t2"  # the next one
    page = client.get("/new").text
    up_to = re.search(r'name="up_to" value="(\d+)"', page)[1]
    assert "No hay nada nuevo por clasificar." in client.post("/new/confirm", data={"up_to": up_to}).text


def test_the_dashboard_says_when_the_bank_needs_attention(client, api):
    client.get(start(client, api))
    assert 'class="message error"' not in client.get("/dashboard").text
    api.errors["/accounts/uid-1/transactions"] = (401, "EXPIRED_SESSION")
    client.post("/bank/update")
    page = client.get("/dashboard").text
    assert 'class="message error"' in page and "Vuelve a conectarlo" in page


def test_a_possible_transfer_in_the_first_history_is_listed_to_review(client, api):
    client.get(start(client, api))
    api.payments["uid-1"] = [payment(
        "2026-01-05", "450.00", creditor={"name": "TALLER INVENTADO"}, remittance_information=["TRASPASO"]
    )]
    client.post("/bank/update")
    page = client.get("/dashboard?month=2026-01").text
    assert "por clasificar" not in page and "1 movimiento por revisar" in page
    review = client.get(re.search(r'href="([^"]*review[^"]*)"', page)[1].replace("&amp;", "&")).text
    assert "TALLER INVENTADO" in review and "Quizá sea un traspaso entre tus cuentas" in review
