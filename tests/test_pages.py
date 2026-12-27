"""The landing page, and the dashboard with its filters."""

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
        "January <span", "All of January 2026", "Expenses by category", '<form class="filters"',
        'id="transactions"', 'id="categories"',
    )]
    assert places == sorted(places)
    assert page.count('<form class="filters"') == 1
    assert "Track +" not in page
    assert shown(page) == NEWEST


def test_filter_by_category(client):
    food = category_id(client, "Food")
    page = dashboard(client, category=food)
    assert shown(page) == ["MERCADONA C", "MERCADONA REFUND", "MERCADONA B", "MERCADONA A"]
    assert f'<option value="{food}" selected>Food</option>' in page


def test_filter_follows_a_renamed_category(client):
    food = category_id(client, "Food")
    client.post(f"/categories/{food}", data={"name": "Comida", "kind": "expense"})
    assert len(shown(dashboard(client, category=food))) == 4


def test_totals_always_cover_the_whole_month(client):
    def totals(page):
        return page[page.index("All of January 2026"):page.index('<form class="filters"')]

    filtered = dashboard(client, category=category_id(client, "Food"), sort="expense")
    assert totals(filtered) == totals(dashboard(client))
    assert "€1,500.00" in totals(filtered) and "€254.00" in totals(filtered)


def test_highest_expense_first_then_money_in(client):
    page = dashboard(client, sort="expense")
    assert shown(page) == [
        "MERCADONA C", "SHOP", "MERCADONA A", "MERCADONA B", "MERCADONA REFUND", "NOMINA ACME",
    ]
    assert '<option value="expense" selected>Highest expense first</option>' in page


def test_filters_work_together(client):
    page = dashboard(client, category=category_id(client, "Food"), sort="expense")
    assert shown(page) == ["MERCADONA C", "MERCADONA A", "MERCADONA B", "MERCADONA REFUND"]
    previous = dashboard(client, month="2025-12", category=category_id(client, "Food"))
    assert shown(previous) == ["MERCADONA OLD"]


@pytest.mark.parametrize("category", ["", "0", "-1", "999", "Food", "1 OR 1=1", "²", "9" * 400])
@pytest.mark.parametrize("sort", ["", "nope"])
def test_values_that_are_not_valid_use_the_defaults(client, category, sort):
    page = dashboard(client, category=category, sort=sort)
    assert shown(page) == NEWEST
    assert '<option value="" selected>All categories</option>' in page
    assert '<option value="newest" selected>Newest first</option>' in page


def test_changing_month_keeps_the_filters(client):
    food = category_id(client, "Food")
    page = dashboard(client, category=food, sort="expense")
    assert link(page, "Previous month") == f"/dashboard?month=2025-12&category={food}&sort=expense"
    assert link(page, "Next month") == f"/dashboard?month=2026-02&category={food}&sort=expense"
    assert shown(client.get(link(page, "Previous month")).text) == ["MERCADONA OLD"]
    assert link(dashboard(client), "Next month") == "/dashboard?month=2026-02"


def test_apply_returns_to_the_filters_and_the_list(client):
    form = re.search(r'<form class="filters".*?>', dashboard(client))[0]
    assert 'id="filters"' in form and 'method="get"' in form and 'action="/dashboard#filters"' in form


def test_filters_can_be_removed_only_when_there_are_any(client):
    def link_in_form(**filters):
        form = re.search(r'<form class="filters".*?</form>', dashboard(client, **filters), re.S)[0]
        return re.findall(r'<a href="([^"]*)">Remove filters</a>', form)

    food = category_id(client, "Food")
    for active in ({"category": food}, {"sort": "expense"}, {"category": food, "sort": "expense"}):
        assert link_in_form(**active) == ["/dashboard?month=2026-01#filters"]
    for none in ({}, {"sort": "newest"}, {"category": "999", "sort": "nope"}):
        assert link_in_form(**none) == []


def test_moving_a_payment_keeps_the_filters(client):
    food, home = category_id(client, "Food"), category_id(client, "Home")
    page = dashboard(client, category=food, sort="expense")
    form = re.search(r'<form method="post" action="/assign">.*?</form>', page, re.S)[0]
    sent = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', form))
    assert (sent["month"], sent["category"], sent["sort"]) == ("2026-01", food, "expense")

    # Moved out of the filtered category: go to the list, because the payment is no longer in it.
    response = client.post(
        "/assign", data=sent | {"category_id": home, "applies_to": "payment"}, follow_redirects=False
    )
    address = f"/dashboard?month=2026-01&category={food}&sort=expense"
    assert response.headers["location"] == address + "#transactions"
    assert shown(client.get(address).text) == ["MERCADONA A", "MERCADONA B", "MERCADONA REFUND"]

    # Still in the list: go back to it.
    response = client.post(
        "/assign", data=sent | {"category_id": home, "applies_to": "payment", "category": ""},
        follow_redirects=False,
    )
    assert response.headers["location"] == (
        f"/dashboard?month=2026-01&sort=expense#t{sent['transaction_id']}"
    )


def test_nothing_found_offers_to_remove_the_filters(client):
    page = dashboard(client, category=category_id(client, "Travel"), sort="expense")
    assert shown(page) == []
    assert '. <a href="/dashboard?month=2026-01#filters">Remove filters</a>' in page
    assert "Remove filters" not in dashboard(client, month="2024-01")
    assert '<a href="/dashboard?month=2026-01">Go to the latest month with data</a>' in (
        dashboard(client, month="2024-01")
    )


def test_changing_categories_returns_to_their_section(client):
    where = {"month": "2026-01", "sort": "expense"}
    response = client.post(
        "/categories", data={"name": "Trips", "kind": "expense"} | where, follow_redirects=False
    )
    assert response.headers["location"] == "/dashboard?month=2026-01&sort=expense#categories"
    trips = category_id(client, "Trips")
    # Deleting the category that is filtered leaves no filter.
    response = client.post(
        f"/categories/{trips}/delete", data={"move_to": category_id(client, "Travel"), "category": trips} | where,
        follow_redirects=False,
    )
    assert response.headers["location"] == "/dashboard?month=2026-01&sort=expense#categories"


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
    assert f"All of {date.today():%B %Y}" in client.get("/dashboard").text
