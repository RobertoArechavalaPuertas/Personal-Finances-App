"""The message that says, once, what a change did, and the steps that ask before doing it."""

import re

import pytest
from fastapi.testclient import TestClient

from finances.web import create_app

PAYMENTS = """date,description,amount,currency,account,reference
2026-01-02,MERCADONA,-50.00,EUR,Main,1
2026-01-03,BIZUM ANA,20.00,EUR,Main,2
"""


@pytest.fixture
def client(tmp_path):
    client = TestClient(create_app(tmp_path / "web.db"), base_url="http://localhost")
    client.post("/load", files={"file": ("bank.csv", PAYMENTS)})
    return client


def said(page):
    return [re.sub(r"<[^>]+>", "", text) for text in re.findall(r'<p class="toast"[^>]*>(.*?)</p>', page, re.S)]


@pytest.mark.parametrize("address, data, message", [
    ("/assign", {"transaction_id": 1, "category_id": 1, "applies_to": "payment"}, "Categoría guardada."),
    ("/assign", {"transaction_id": 1, "category_id": 1, "applies_to": "merchant"}, "Categoría guardada para este comercio."),
    ("/pays-back/2", {"expense_id": 1}, "Enlazado. Ahora se descuenta de ese gasto."),
    ("/pays-back/2/undo", {"transaction_id": 2}, "Desenlazado."),
    ("/new/confirm", {"up_to": 2}, "Sugerencias aceptadas."),
    ("/categories", {"name": "Regalos", "kind": "expense"}, "Categoría añadida."),
    ("/categories/1", {"name": "Regalos", "kind": "expense"}, "Categoría guardada."),
    ("/categories/1/delete", {"move_to": 2}, "Categoría eliminada."),
])
def test_a_change_is_said_once(client, address, data, message):
    page = client.post(address, data=data)
    assert page.status_code == 200 and said(page.text) == [message]
    assert said(client.get("/dashboard").text) == []


def test_a_made_up_message_is_not_shown(client):
    assert said(client.get("/dashboard", headers={"cookie": "done=<b>x</b>"}).text) == []


def test_a_mistake_says_nothing_was_done(client):
    page = client.post("/categories", data={"name": "", "kind": "expense"})
    assert page.status_code == 400 and said(page.text) == []


def test_a_style_does_not_use_up_the_message(client):
    client.post("/categories", data={"name": "Regalos", "kind": "expense"}, follow_redirects=False)
    client.get("/static/style.css")
    assert said(client.get("/dashboard").text) == ["Categoría añadida."]


def test_adding_from_edit_categories_goes_back_there(client):
    form = re.search(r'<div class="window new-category.*?</form>', client.get("/categories?month=2026-01").text, re.S)[0]
    sent = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', form))
    response = client.post("/categories", data=sent | {"name": "Regalos", "kind": "expense"}, follow_redirects=False)
    assert response.headers["location"] == "/categories?month=2026-01"
    page = client.post("/categories", data=sent | {"name": "comida", "kind": "expense"}).text
    assert '<input type="hidden" name="back" value="categories">' in page
    assert 'href="/categories?month=2026-01">Cancelar</a>' in page


def test_deleting_a_category_asks_first(client):
    page = client.get("/categories").text
    assert re.search(r'<button type="button"[^>]*popovertarget="delete-1">Eliminar</button>', page)
    window = re.search(r'<div class="window" id="delete-1" popover.*?</form>', page, re.S)[0]
    assert 'action="/categories/1/delete"' in window and 'name="move_to"' in window
