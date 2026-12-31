"""The landing page, and the dashboard with its category filter."""

import re
from datetime import date

import pytest
from fastapi.testclient import TestClient

from finances.dates import month_title
from finances.web import create_app

# Booked in this order. SHOP is Uncategorized until it is moved.
PAYMENTS = """date,description,amount,currency,account,reference
2026-01-02,MERCADONA A,-50.00,EUR,Main,1
2026-01-03,NOMINA ACME,1500.00,EUR,Main,2
2026-01-04,SHOP,-80.00,EUR,Main,3
2026-01-05,MERCADONA B,-9.00,EUR,Main,4
2026-01-06,MERCADONA REFUND,5.00,EUR,Main,5
2026-01-07,MERCADONA C,-120.00,EUR,Main,6
2025-12-31,MERCADONA OLD,-1.00,EUR,Main,7
"""
NEWEST = ["MERCADONA C", "MERCADONA REFUND", "MERCADONA B", "SHOP", "NOMINA ACME", "MERCADONA A"]


@pytest.fixture
def client(tmp_path):
    client = TestClient(create_app(tmp_path / "web.db"), base_url="http://localhost")
    client.post("/load", files={"file": ("bank.csv", PAYMENTS)})
    return client


def dashboard(client, **filters):
    response = client.get("/dashboard", params={"month": "2026-01"} | filters)
    assert response.status_code == 200
    return response.text


def shown(page):
    return re.findall(r'<span class="description">(.*?)</span>', page)


def category_id(client, name):
    return re.search(rf'<option value="(\d+)">{name}</option>', client.get("/categories").text)[1]


def heading(page):
    return re.sub(r"<[^>]+>", "", re.search(r"<h1.*?</h1>", page)[0])


def picker(page):
    """The dropdown: its text, and its links as (address, is current, name)."""
    block = re.search(r'<details class="picker.*?</details>', page, re.S)[0]
    summary = re.sub(r"<[^>]+>", "", re.search(r"<summary>(.*?)</summary>", block, re.S)[1]).strip()
    links = re.findall(r'<a href="([^"]*)"( aria-current="true")?>(.*?)</a>', block)
    return summary, [(address.replace("&amp;", "&"), bool(current), name) for address, current, name in links]


def current_page(page):
    return re.findall(r'<a [^>]*aria-current="page"[^>]*>.*?<span[^>]*>(.*?)</span></a>', page)


def link(page, label):
    return re.search(rf'<a href="([^"]*)" aria-label="{label}"', page)[1].replace("&amp;", "&")


def test_landing(client):
    response = client.get("/")
    main = response.text.split("<main")[1]
    assert re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", re.search(r"<h1.*?</h1>", main, re.S)[0])).strip() == (
        "Cuentas claras Futuro brillante"
    )
    assert re.findall(r'<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', main) == [
        ("/dashboard", "Ver mi resumen"), ("/bank", "Conectar un banco"),
    ]
    assert '<img src="/static/piggy-bank-night.webp" width="1536" height="1024" alt="">' in main
    assert "€" not in response.text and "MERCADONA" not in response.text
    image = client.get("/static/piggy-bank-night.webp")
    assert image.headers["content-type"] == "image/webp"


def test_only_own_images_were_added_to_the_security_policy(client):
    assert client.get("/").headers["content-security-policy"] == (
        "default-src 'none'; img-src 'self'; style-src 'self'; form-action 'self';"
        " base-uri 'none'; frame-ancestors 'none'"
    )


@pytest.mark.parametrize(
    "path, current",
    [("/", "Inicio"), ("/dashboard", "Resumen"), ("/analytics", "Gráficos"), ("/bank", "Banco"), ("/load", "Cargar")],
)
def test_navigation_is_on_every_page(client, path, current):
    page = client.get(path).text
    # The dashboard and the charts also carry their month, tested in test_analytics.py.
    nav = re.sub(r"\?month=[0-9-]+", "", re.search(r"<nav.*?</nav>", page, re.S)[0])
    assert re.findall(r'href="([^"]+)"', nav) == ["/", "/dashboard", "/analytics", "/bank", "/load"]
    assert current_page(page) == [current]
    # The same menu everywhere: only the mark of the current page changes.
    home_nav = re.search(r"<nav.*?</nav>", client.get("/").text, re.S)[0]
    mark = ' aria-current="page"'
    assert nav.replace(mark, "") == home_nav.replace(mark, "")
    assert "<body>" in page


def test_loading_leads_to_the_dashboard(client):
    assert 'href="/dashboard">Ver este mes' in client.post("/load-sample").text


def test_dashboard_has_everything_in_order(client):
    page = dashboard(client)
    places = [page.index(text) for text in (
        "Enero <span", '<dl class="totals"', ">Añadir categoría</button>", '<details class="breakdown',
        '<details class="picker', 'id="transactions"',
    )]
    assert places == sorted(places)
    assert heading(page) == "Enero 2026"
    for gone in ("Track +", "Aplicar", "Quitar filtros", 'id="categories"', "Eliminar", "Añadir gasto", "por categoría"):
        assert gone not in page
    assert shown(page) == NEWEST


def test_cards_in_order(client):
    cards = re.search(r'<dl class="totals".*?</dl>', dashboard(client), re.S)[0]
    assert re.findall(r"<div[^>]*><dt>(.*?)</dt><dd>(.*?)</dd></div>", cards) == [
        ("Balance", "1.246,00\xa0€"), ("Ingresos", "1.500,00\xa0€"), ("Gastos", "254,00\xa0€"), ("Ahorro", "0,00\xa0€"),
    ]


def test_totals_always_cover_the_whole_month(client):
    def totals(page):
        return re.search(r'<dl class="totals".*?</dl>', page, re.S)[0]

    assert totals(dashboard(client, category=category_id(client, "Comida"))) == totals(dashboard(client))


def test_dropdown_lists_every_category(client):
    client.post("/categories", data={"name": "Escapadas", "kind": "expense"})
    summary, links = picker(dashboard(client))
    assert summary == "Categoría: Todas"
    assert links[0] == ("/dashboard?month=2026-01#transactions", True, "Todas")
    names = [name for _, _, name in links]
    assert {"Escapadas", "Comida", "Viajes", "Traspasos", "Nómina", "Sin categoría"} < set(names)
    assert len(names) == len(set(names))
    assert [current for _, current, _ in links].count(True) == 1


def test_dropdown_applies_a_category(client):
    food = category_id(client, "Comida")
    address = next(address for address, _, name in picker(dashboard(client))[1] if name == "Comida")
    assert address == f"/dashboard?month=2026-01&category={food}#transactions"
    page = client.get(address).text
    assert shown(page) == ["MERCADONA C", "MERCADONA REFUND", "MERCADONA B", "MERCADONA A"]
    summary, links = picker(page)
    assert summary == "Categoría: Comida"
    assert [name for _, current, name in links if current] == ["Comida"]


def test_filter_follows_a_renamed_category(client):
    food = category_id(client, "Comida")
    client.post(f"/categories/{food}", data={"name": "Comida & <b>", "kind": "expense"})
    page = dashboard(client, category=food)
    assert len(shown(page)) == 4
    assert picker(page)[0] == "Categoría: Comida &amp; &lt;b&gt;"


@pytest.mark.parametrize("category", ["", "0", "-1", "999", "Comida", "1 OR 1=1", "²", "9" * 400])
def test_a_category_that_is_not_valid_shows_them_all(client, category):
    page = dashboard(client, category=category)
    assert shown(page) == NEWEST
    assert picker(page)[0] == "Categoría: Todas"


@pytest.mark.parametrize("sort", ["expense", "newest", "nope"])
def test_sort_in_an_old_address_is_ignored(client, sort):
    page = dashboard(client, sort=sort)
    assert shown(page) == NEWEST
    assert "sort" not in page


def test_changing_month_keeps_the_category(client):
    food = category_id(client, "Comida")
    page = dashboard(client, category=food)
    assert link(page, "Mes anterior") == f"/dashboard?month=2025-12&category={food}"
    assert link(page, "Mes siguiente") == f"/dashboard?month=2026-02&category={food}"
    assert shown(client.get(link(page, "Mes anterior")).text) == ["MERCADONA OLD"]
    assert link(dashboard(client), "Mes siguiente") == "/dashboard?month=2026-02"


def test_amounts_have_a_sign_and_a_color(client):
    client.post("/load", files={"file": ("more.csv", """date,description,amount,currency,account,reference
2026-03-01,MERCADONA,-55.21,EUR,Main,a
2026-03-02,NOMINA ACME,2150.00,EUR,Main,b
2026-03-03,MERCADONA REFUND,19.95,EUR,Main,c
2026-03-04,TRASPASO AHORRO,-250.00,EUR,Main,d
2026-03-05,TRASPASO AHORRO,30.00,EUR,Main,e
""")})
    page = dashboard(client, month="2026-03")
    listed = page[page.index('id="transactions"'):page.index('id="add-category"')]
    assert re.findall(r'<span class="(amount[^"]*)">(.*?)</span>', listed) == [
        ("amount", "+30,00\xa0€"),
        ("amount", "−250,00\xa0€"),
        ("amount in", "+19,95\xa0€"),
        ("amount in", "+2.150,00\xa0€"),
        ("amount out", "−55,21\xa0€"),
    ]
    # Outside the list, amounts stay plain.
    assert not re.search(r"\+\d", page.replace(listed, ""))


def test_moving_a_payment_keeps_the_category(client):
    food, home = category_id(client, "Comida"), category_id(client, "Casa")
    page = dashboard(client, category=food)
    form = re.search(r'<form method="post" action="/assign">.*?</form>', page, re.S)[0]
    assert "Todos los de este comercio" in form and "Solo este" in form
    sent = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', form))
    assert (sent["month"], sent["category"]) == ("2026-01", food)

    # Moved out of the chosen category: go to the next one, because the payment is no longer in it.
    response = client.post(
        "/assign", data=sent | {"category_id": home, "applies_to": "payment"}, follow_redirects=False
    )
    address = f"/dashboard?month=2026-01&category={food}"
    refund = re.search(r'id="(t\d+)">(?:(?!<li).)*?MERCADONA REFUND', page, re.S)[1]
    assert response.headers["location"] == f"{address}#{refund}"
    assert shown(client.get(address).text) == ["MERCADONA REFUND", "MERCADONA B", "MERCADONA A"]

    # Still in the list: go back to it.
    response = client.post(
        "/assign", data=sent | {"category_id": home, "applies_to": "payment", "category": ""},
        follow_redirects=False,
    )
    assert response.headers["location"] == f"/dashboard?month=2026-01#t{sent['transaction_id']}"


def test_nothing_found_offers_all_categories(client):
    travel = category_id(client, "Viajes")
    page = dashboard(client, category=travel)
    assert shown(page) == []
    assert "No hay nada en «Viajes» este mes." in page
    assert '<a href="/dashboard?month=2026-01#transactions">Ver todas las categorías</a>' in page
    empty = dashboard(client, month="2024-01", category=travel)
    assert f'href="/dashboard?month=2026-01&amp;category={travel}">Ir al último mes con datos</a>' in empty


def window(page):
    return re.search(r'<div class="window.*?</form>', page, re.S)[0]


def test_add_category_opens_a_window_without_javascript(client):
    page = dashboard(client)
    assert re.search(r'<button [^>]*popovertarget="add-category">Añadir categoría</button>', page)
    form = window(page)
    assert re.search(r'<div [^>]*id="add-category" popover ', form)
    assert re.search(r'<button [^>]*popovertargetaction="hide">Cancelar</button>', form)
    assert re.findall(r'name="kind" value="(\w+)"', form) == ["expense", "income", "savings"]
    assert '<input id="new-name" type="text" name="name"' in form
    assert "<script" not in page


@pytest.mark.parametrize("filters", [{}, {"category": "1"}, {"show": "review"}])
def test_adding_a_category_returns_to_the_same_view(client, filters):
    page = dashboard(client, **filters)
    sent = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', window(page)))
    assert sent == {"month": "2026-01"} | filters
    response = client.post(
        "/categories", data=sent | {"name": "Regalos", "kind": "income"}, follow_redirects=False
    )
    query = "".join(f"&{name}={value}" for name, value in filters.items())
    assert response.headers["location"] == f"/dashboard?month=2026-01{query}"
    assert "Regalos" in [name for _, _, name in picker(client.get(response.headers["location"]).text)[1]]


def test_a_mistake_shows_the_form_in_a_page_with_what_was_typed(client):
    response = client.post(
        "/categories", data={"name": 'COMIDA', "kind": "income", "month": "2026-01", "category": "1"}
    )
    page = response.text
    assert response.status_code == 400 and "Ya hay una categoría que se llama «Comida»." in page
    assert 'value="COMIDA"' in page and 'value="income" checked' in page
    assert "popover" not in page and current_page(page) == ["Resumen"]
    assert '<input type="hidden" name="category" value="1">' in page
    assert 'href="/dashboard?month=2026-01&amp;category=1">Cancelar</a>' in page
    page = client.post("/categories", data={"name": '"><b>' * 9, "kind": "expense"}).text
    assert "<b>" not in page and "entre 1 y 40 caracteres" in page


def test_edit_categories_page(client):
    food = category_id(client, "Comida")
    page = dashboard(client, category=food)
    address = re.search(r'<a href="([^"]*)">Editar categorías</a>', page)[1].replace("&amp;", "&")
    assert address == f"/categories?month=2026-01&category={food}"
    page = client.get(address).text
    assert current_page(page) == ["Resumen"]
    assert f'href="/dashboard?month=2026-01&amp;category={food}">Volver al resumen</a>' in page

    where = {"month": "2026-01", "category": food}
    response = client.post(
        f"/categories/{food}", data={"name": "Comida", "kind": "ignored"} | where, follow_redirects=False
    )
    assert response.headers["location"] == address
    assert picker(dashboard(client, category=food))[0] == "Categoría: Comida"
    response = client.post(f"/categories/{food}", data={"name": "viajes", "kind": "expense"} | where)
    assert response.status_code == 400 and "Ya hay" in response.text and "Editar categorías" in response.text
    # Deleting the chosen category leaves no filter.
    response = client.post(
        f"/categories/{food}/delete", data={"move_to": category_id(client, "Viajes")} | where,
        follow_redirects=False,
    )
    assert response.headers["location"] == "/categories?month=2026-01"


def test_breakdown_leads_from_the_payments_to_the_cards(client):
    block = re.search(r'<details class="breakdown.*?</details>', dashboard(client), re.S)[0]
    assert "Cómo se calcula" in block and "<details open" not in block
    rows = [re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row) for row in re.findall(r"<tr>(.*?)</tr>", block)]
    assert rows == [
        ["", "Entra", "Sale"],
        ["Todos los movimientos", "1.505,00\xa0€", "259,00\xa0€"],
        ["No cuenta, como los traspasos", "0,00\xa0€", "0,00\xa0€"],
        ["Compensado en Comida", "−5,00\xa0€", "−5,00\xa0€"],
        ["", "Ingresos", "Gastos"],
        ["Resultado", "1.500,00\xa0€", "254,00\xa0€"],
        ["Balance: ingresos − gastos", "1.246,00\xa0€"],
    ]
    assert "El balance es el resultado del mes, no el dinero que tienes en la cuenta." in block


def test_payments_to_review(client):
    client.post("/load", files={"file": ("more.csv", """date,description,amount,currency,account,reference
2026-01-08,LIDL,7.00,EUR,Main,a
""")})
    page = dashboard(client)
    assert '<a href="/dashboard?month=2026-01&amp;show=review#transactions">2 movimientos por revisar</a>' in page
    assert "Aún sin categoría" not in page
    page = dashboard(client, show="review")
    assert shown(page) == ["LIDL", "SHOP"]
    assert re.findall(r'<span class="reason">(.*?)</span>', page) == [
        "Es dinero que entra, pero «Comida» es de gastos", "Aún sin categoría",
    ]
    assert link(page, "Mes siguiente") == "/dashboard?month=2026-02&show=review"

    # Reviewing one goes back to the list, without it.
    form = re.search(r'<form method="post" action="/assign">.*?</form>', page, re.S)[0]
    sent = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', form))
    response = client.post(
        "/assign", data=sent | {"category_id": category_id(client, "Comida"), "applies_to": "payment"},
        follow_redirects=False,
    )
    shop = re.findall(r'<li class="transaction" id="(t\d+)">', page)[1]
    assert response.headers["location"] == f"/dashboard?month=2026-01&show=review#{shop}"
    assert shown(dashboard(client, show="review")) == ["SHOP"]


def test_nothing_to_review(client):
    page = dashboard(client, month="2025-12", show="review")
    assert "No hay nada por revisar este mes." in page and "por revisar</a>" not in page
    assert '<a href="/dashboard?month=2025-12#transactions">Ver todos los movimientos</a>' in page


def test_nothing_can_change_the_payments_themselves(client):
    """Only the category can be chosen: no form has a date, a text or an amount."""
    fields = set(re.findall(r'<(?:input|select|button)[^>]* name="(\w+)"', dashboard(client, category="1")))
    assert fields == {"month", "category", "kind", "name", "transaction_id", "category_id", "applies_to"}


def test_opens_on_this_month(client):
    assert heading(client.get("/dashboard").text) == f"{month_title(date.today())} {date.today().year}"
