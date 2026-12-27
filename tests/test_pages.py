"""The landing page, and the dashboard with its category filter."""

import re
from datetime import date

import pytest
from fastapi.testclient import TestClient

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
    return re.search(rf'<option value="(\d+)">{name}</option>', client.get("/dashboard").text)[1]


def heading(page):
    return re.sub(r"<[^>]+>", "", re.search(r"<h1.*?</h1>", page)[0])


def picker(page):
    """The dropdown: its text, and its links as (address, is current, name)."""
    block = re.search(r'<details class="picker.*?</details>', page, re.S)[0]
    summary = re.sub(r"<[^>]+>", "", re.search(r"<summary>(.*?)</summary>", block, re.S)[1]).strip()
    links = re.findall(r'<a href="([^"]*)"( aria-current="true")?>(.*?)</a>', block)
    return summary, [(address.replace("&amp;", "&"), bool(current), name) for address, current, name in links]


def current_page(page):
    return re.findall(r'<a [^>]*aria-current="page"[^>]*>(.*?)</a>', page)


def link(page, label):
    return re.search(rf'<a href="([^"]*)" aria-label="{label}"', page)[1].replace("&amp;", "&")


def test_landing(client):
    response = client.get("/")
    main = response.text.split("<main")[1]
    assert re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", re.search(r"<h1.*?</h1>", main, re.S)[0])).strip() == (
        "Smarter money Brighter future"
    )
    assert re.findall(r'<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', main) == [("/dashboard", "Track +")]
    assert '<img src="/static/piggy-bank.webp" width="1536" height="1024" alt="">' in main
    assert "€" not in response.text and "MERCADONA" not in response.text
    image = client.get("/static/piggy-bank.webp")
    assert image.headers["content-type"] == "image/webp"


def test_only_own_images_were_added_to_the_security_policy(client):
    assert client.get("/").headers["content-security-policy"] == (
        "default-src 'none'; img-src 'self'; style-src 'self'; form-action 'self';"
        " base-uri 'none'; frame-ancestors 'none'"
    )


@pytest.mark.parametrize(
    "path, current",
    [("/", "Home"), ("/dashboard", "Dashboard"), ("/bank", "Bank"), ("/load", "Load data")],
)
def test_navigation_is_on_every_page(client, path, current):
    page = client.get(path).text
    nav = re.search(r"<nav.*?</nav>", page, re.S)[0]
    assert re.findall(r'href="([^"]+)"', nav) == ["/", "/dashboard", "/bank", "/load"]
    assert current_page(page) == [current]
    # The same menu everywhere: only the mark of the current page changes.
    home_nav = re.search(r"<nav.*?</nav>", client.get("/").text, re.S)[0]
    mark = ' aria-current="page"'
    assert nav.replace(mark, "") == home_nav.replace(mark, "")
    assert "<body>" in page


def test_old_addresses(client):
    response = client.get("/categories", follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/dashboard#categories"
    assert 'href="/dashboard">See this month' in client.post("/load-sample").text


def test_dashboard_has_everything_in_order(client):
    page = dashboard(client)
    places = [page.index(text) for text in (
        "January <span", '<dl class="totals"', '<details class="picker', 'id="transactions"',
        "Expenses by category", 'id="categories"',
    )]
    assert places == sorted(places)
    assert heading(page) == "January 2026"
    for gone in ("Track +", "All of January", "Apply", "Remove filters", "Newest first", 'method="get"'):
        assert gone not in page
    assert shown(page) == NEWEST


def test_three_cards_in_order(client):
    cards = re.search(r'<dl class="totals".*?</dl>', dashboard(client), re.S)[0]
    assert re.findall(r"<div><dt>(.*?)</dt><dd>(.*?)</dd></div>", cards) == [
        ("Income", "€1,500.00"), ("Expenses", "€254.00"), ("Balance", "€1,246.00"),
    ]


def test_totals_always_cover_the_whole_month(client):
    def totals(page):
        overview = page[page.index("Expenses by category"):page.index('id="categories"')]
        return re.search(r'<dl class="totals".*?</dl>', page, re.S)[0], overview

    assert totals(dashboard(client, category=category_id(client, "Food"))) == totals(dashboard(client))


def test_dropdown_lists_every_category(client):
    client.post("/categories", data={"name": "Escapadas", "kind": "expense"})
    summary, links = picker(dashboard(client))
    assert summary == "Category: All categories"
    assert links[0] == ("/dashboard?month=2026-01#transactions", True, "All categories")
    names = [name for _, _, name in links]
    assert {"Escapadas", "Food", "Travel", "Transfers", "Salary", "Uncategorized"} < set(names)
    assert len(names) == len(set(names))
    assert [current for _, current, _ in links].count(True) == 1


def test_dropdown_applies_a_category(client):
    food = category_id(client, "Food")
    address = next(address for address, _, name in picker(dashboard(client))[1] if name == "Food")
    assert address == f"/dashboard?month=2026-01&category={food}#transactions"
    page = client.get(address).text
    assert shown(page) == ["MERCADONA C", "MERCADONA REFUND", "MERCADONA B", "MERCADONA A"]
    summary, links = picker(page)
    assert summary == "Category: Food"
    assert [name for _, current, name in links if current] == ["Food"]


def test_filter_follows_a_renamed_category(client):
    food = category_id(client, "Food")
    client.post(f"/categories/{food}", data={"name": "Comida & <b>", "kind": "expense"})
    page = dashboard(client, category=food)
    assert len(shown(page)) == 4
    assert picker(page)[0] == "Category: Comida &amp; &lt;b&gt;"


@pytest.mark.parametrize("category", ["", "0", "-1", "999", "Food", "1 OR 1=1", "²", "9" * 400])
def test_a_category_that_is_not_valid_shows_them_all(client, category):
    page = dashboard(client, category=category)
    assert shown(page) == NEWEST
    assert picker(page)[0] == "Category: All categories"


@pytest.mark.parametrize("sort", ["expense", "newest", "nope"])
def test_sort_in_an_old_address_is_ignored(client, sort):
    page = dashboard(client, sort=sort)
    assert shown(page) == NEWEST
    assert "sort" not in page


def test_changing_month_keeps_the_category(client):
    food = category_id(client, "Food")
    page = dashboard(client, category=food)
    assert link(page, "Previous month") == f"/dashboard?month=2025-12&category={food}"
    assert link(page, "Next month") == f"/dashboard?month=2026-02&category={food}"
    assert shown(client.get(link(page, "Previous month")).text) == ["MERCADONA OLD"]
    assert link(dashboard(client), "Next month") == "/dashboard?month=2026-02"


def test_amounts_have_a_sign_and_a_color(client):
    client.post("/load", files={"file": ("more.csv", """date,description,amount,currency,account,reference
2026-03-01,MERCADONA,-55.21,EUR,Main,a
2026-03-02,NOMINA ACME,2150.00,EUR,Main,b
2026-03-03,MERCADONA REFUND,19.95,EUR,Main,c
2026-03-04,TRASPASO AHORRO,-250.00,EUR,Main,d
2026-03-05,TRASPASO AHORRO,30.00,EUR,Main,e
""")})
    page = dashboard(client, month="2026-03")
    listed = page[page.index('id="transactions"'):page.index("Expenses by category")]
    assert re.findall(r'<span class="(amount[^"]*)">(.*?)</span>', listed) == [
        ("amount", "+€30.00"),
        ("amount", "−€250.00"),
        ("amount in", "+€19.95"),
        ("amount in", "+€2,150.00"),
        ("amount out", "−€55.21"),
    ]
    # Outside the list, amounts stay plain.
    assert "+€" not in page.replace(listed, "")


def test_moving_a_payment_keeps_the_category(client):
    food, home = category_id(client, "Food"), category_id(client, "Home")
    page = dashboard(client, category=food)
    form = re.search(r'<form method="post" action="/assign">.*?</form>', page, re.S)[0]
    assert "All from this merchant" in form and "Only this one" in form
    sent = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', form))
    assert (sent["month"], sent["category"]) == ("2026-01", food)

    # Moved out of the chosen category: go to the list, because the payment is no longer in it.
    response = client.post(
        "/assign", data=sent | {"category_id": home, "applies_to": "payment"}, follow_redirects=False
    )
    address = f"/dashboard?month=2026-01&category={food}"
    assert response.headers["location"] == address + "#transactions"
    assert shown(client.get(address).text) == ["MERCADONA REFUND", "MERCADONA B", "MERCADONA A"]

    # Still in the list: go back to it.
    response = client.post(
        "/assign", data=sent | {"category_id": home, "applies_to": "payment", "category": ""},
        follow_redirects=False,
    )
    assert response.headers["location"] == f"/dashboard?month=2026-01#t{sent['transaction_id']}"


def test_nothing_found_offers_all_categories(client):
    travel = category_id(client, "Travel")
    page = dashboard(client, category=travel)
    assert shown(page) == []
    assert (
        'Nothing in Travel this month. <a href="/dashboard?month=2026-01#transactions">See all categories</a>'
    ) in page
    empty = dashboard(client, month="2024-01", category=travel)
    assert "See all categories" not in empty
    assert f'<a href="/dashboard?month=2026-01&amp;category={travel}">Go to the latest month with data</a>' in empty


def test_changing_categories_keeps_the_filter_and_returns_to_their_section(client):
    food = category_id(client, "Food")
    where = {"month": "2026-01", "category": food}
    response = client.post(
        "/categories", data={"name": "Trips", "kind": "expense"} | where, follow_redirects=False
    )
    assert response.headers["location"] == f"/dashboard?month=2026-01&category={food}#categories"
    trips = category_id(client, "Trips")
    # Deleting the chosen category leaves no filter.
    response = client.post(
        f"/categories/{trips}/delete",
        data={"move_to": category_id(client, "Travel"), "month": "2026-01", "category": trips},
        follow_redirects=False,
    )
    assert response.headers["location"] == "/dashboard?month=2026-01#categories"


def test_category_errors_are_shown_in_their_section(client):
    response = client.post("/categories", data={"name": "food", "kind": "expense", "month": "2026-01"})
    assert response.status_code == 400
    section = response.text[response.text.index('id="categories"'):]
    assert "already" in section and shown(response.text) == NEWEST
    assert current_page(response.text) == ["Dashboard"]
    # The address in every form brings the browser to the section, also when there is an error.
    actions = re.findall(r'action="(/categories[^"]*)"', section)
    assert len(actions) > 3 and all(a.endswith("#categories") for a in actions)


def test_opens_on_this_month(client):
    assert heading(client.get("/dashboard").text) == f"{date.today():%B %Y}"
