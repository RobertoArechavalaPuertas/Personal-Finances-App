"""The month's totals as pie charts."""

import math
import re

import pytest
from fastapi.testclient import TestClient

from finances import db, shared
from finances.charts import COLORS, EVERY_COLOR, OTHER, pie
from finances.web import create_app

HEADER = "date,description,amount,currency,account,reference\n"


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "web.db"), base_url="http://localhost")


def load(client, *payments):
    rows = "".join(f"{day},{text},{amount},EUR,Main,r{n}\n" for n, (day, text, amount) in enumerate(payments))
    assert client.post("/load", files={"file": ("a.csv", HEADER + rows)}).status_code == 200


def charts(client, month="2026-01"):
    """The two sections, expenses first."""
    response = client.get("/analytics", params={"month": month})
    assert response.status_code == 200
    sections = re.findall(r"<section>.*?</section>", response.text, re.S)
    assert [re.search(r"<h2>(.*?)</h2>", s)[1] for s in sections] == ["Gastos por categoría", "Ingresos por categoría"]
    return sections


def total(section):
    return re.search(r'<p class="total">(.*?)</p>', section)[1]


def listed(section):
    return re.findall(
        r'<span class="what">(.*?)</span>\s*<span class="amount">(.*?)</span>\s*<span class="percent">(.*?)</span>',
        section,
    )


def edges(path):
    """The points on the edge of a slice: where it starts, its middle and where it ends."""
    numbers = [float(n) for n in re.findall(r"-?[\d.]+", re.sub(r"A100 100 0 0 1", " ", path))]
    return list(zip(numbers[2::2], numbers[3::2]))


def assert_full_circle(chart):
    assert sum(s.cents for s in chart.slices) == chart.drawn
    place, turned = (0, -100), 0
    for s in chart.slices:
        start, middle, end = edges(s.path)
        assert start == place
        for one, other in ((start, middle), (middle, end)):
            step = (math.atan2(other[1], other[0]) - math.atan2(one[1], one[0])) % (2 * math.pi)
            assert step <= math.pi + 1e-4 or step > 2 * math.pi - 1e-4  # clockwise, half a turn at most
            turned += step if step <= math.pi + 1e-4 else 0
        place = end
    assert place == (0, -100) and turned == pytest.approx(2 * math.pi, abs=1e-3)


def test_slices_from_largest_to_smallest_clockwise_from_the_top():
    chart = pie([("B", 2500), ("A", 5000), ("C", 2500)])
    assert [(s.name, s.start, s.percent) for s in chart.slices] == [
        ("A", 0, "50,0\xa0%"), ("B", 5000, "25,0\xa0%"), ("C", 7500, "25,0\xa0%"),
    ]
    assert [edges(s.path) for s in chart.slices] == [
        [(0, -100), (100, 0), (0, 100)],
        [(0, 100), (-70.711, 70.711), (-100, 0)],
        [(-100, 0), (-70.711, -70.711), (0, -100)],
    ]
    assert len(chart.separators) == 3
    assert_full_circle(chart)


@pytest.mark.parametrize("cents", [
    [1], [999999999], [1, 1], [1, 2, 3], [100000000, 1], [70000, 1, 1, 1], list(range(1, 9)), list(range(1, 30)),
])
def test_always_a_full_circle(cents):
    chart = pie([(f"C{n}", c) for n, c in enumerate(cents)])
    assert chart.drawn == sum(cents)
    assert_full_circle(chart)


def test_one_category_is_a_whole_circle():
    chart = pie([("Comida", 1234)])
    [only] = chart.slices
    assert edges(only.path) == [(0, -100), (0, 100), (0, -100)]
    assert only.percent == "100,0\xa0%" and chart.separators == []


def test_a_tiny_slice_is_not_covered_by_its_separators():
    chart = pie([("Big", 1000000), ("Tiny", 100)])
    assert chart.slices[1].percent == "<0,1\xa0%"
    width_on_the_edge = 2 * math.pi * 100 * 100 / 1000100
    assert all(0 < line.width < width_on_the_edge / 2 for line in chart.separators)


def test_up_to_eight_are_drawn_and_more_are_grouped():
    totals = [(f"C{n}", 100 - n) for n in range(8)]
    assert [s.name for s in pie(totals).slices] == [name for name, _ in totals]
    chart = pie(totals + [("C8", 10), ("C9", -5)])
    assert [s.name for s in chart.slices] == [f"C{n}" for n in range(7)] + [OTHER]
    other = chart.slices[-1]
    assert other.cents == 93 + 10 and [name for name, _, _ in other.members] == ["C7", "C8"]
    assert other.color == "slice-other" and chart.not_drawn == [("C9", -5)]
    assert_full_circle(chart)


@pytest.mark.parametrize("count", range(1, 12))
def test_every_slice_has_its_own_color(count):
    chart = pie([(f"C{n}", 100 - n) for n in range(count)])
    colors = [s.color for s in chart.slices]
    assert len(set(colors)) == len(colors) == min(count, 8)
    # Violet and blue look alike, and the last slice touches the first.
    assert COLORS[7][-1] != 7 and EVERY_COLOR[-1] != 7
    assert colors[0] == "slice-1" and (len(colors) < 3 or colors[-1] != "slice-7")


def test_same_totals_as_the_cards(client):
    load(client,
         ("2026-01-02", "MERCADONA", "-50.00"), ("2026-01-03", "ZARA", "-30.00"),
         ("2026-01-04", "ZARA REFUND", "10.00"), ("2026-01-05", "NOMINA ACME", "1500.00"),
         ("2026-01-06", "TRASPASO", "-400.00"), ("2026-01-07", "ANA FICTICIA", "5.00"))
    cards = re.findall(r"<dt>.*?</dt><dd>(.*?)</dd>", client.get("/dashboard?month=2026-01").text)
    expenses, income = charts(client)
    assert ("1.435,00\xa0€", total(income), total(expenses)) == ("1.435,00\xa0€", "1.505,00\xa0€", "70,00\xa0€") == tuple(cards[:3])
    assert listed(expenses) == [("Comida", "50,00\xa0€", "71,4\xa0%"), ("Compras", "20,00\xa0€", "28,6\xa0%")]
    assert listed(income) == [("Nómina", "1.500,00\xa0€", "99,7\xa0%"), ("Sin categoría", "5,00\xa0€", "0,3\xa0%")]
    assert "Traspasos" not in expenses + income
    assert 'aria-label="Gastos por categoría. Comida 50,00\xa0€ (71,4\xa0%), Compras 20,00\xa0€ (28,6\xa0%)"' in expenses


def test_a_linked_refund_is_already_taken_off(client, tmp_path):
    load(client, ("2026-01-10", "RESTAURANTE SOL", "-40.00"), ("2026-01-11", "BIZUM ANA", "20.00"))
    conn = db.connect(tmp_path / "web.db")
    shared.link(conn, 2, 1)
    conn.close()
    expenses, income = charts(client)
    assert total(expenses) == "20,00\xa0€" and listed(expenses) == [("Comer fuera", "20,00\xa0€", "100,0\xa0%")]
    assert total(income) == "0,00\xa0€" and "Sin ingresos este mes." in income and "<path class=" not in income


def test_negative_and_zero_categories_are_only_listed(client):
    load(client,
         ("2026-01-02", "MERCADONA", "-60.00"), ("2026-01-02", "TAXI", "-20.00"),
         ("2026-01-03", "ZARA REFUND", "30.00"),
         ("2026-01-04", "CINE", "-5.00"), ("2026-01-05", "CINE REFUND", "5.00"))
    expenses, _ = charts(client)
    assert total(expenses) == "50,00\xa0€"
    assert listed(expenses) == [
        ("Comida", "60,00\xa0€", "75,0\xa0%"), ("Transporte", "20,00\xa0€", "25,0\xa0%"), ("Ocio", "0,00\xa0€", ""),
        ("Compras", "−30,00\xa0€", ""),
    ]
    assert expenses.count("<path") == 2
    assert "los porcentajes son de los 80,00\xa0€ dibujados" in expenses


def test_all_negative(client):
    load(client, ("2026-01-03", "ZARA REFUND", "30.00"))
    expenses, _ = charts(client)
    assert total(expenses) == "−30,00\xa0€" and "<path" not in expenses
    assert "No hay nada que dibujar" in expenses and listed(expenses) == [("Compras", "−30,00\xa0€", "")]


def test_a_month_without_data(client):
    expenses, income = charts(client)
    assert "Sin gastos este mes." in expenses and "Sin ingresos este mes." in income
    assert "último mes" not in client.get("/analytics").text
    load(client, ("2026-01-03", "ZARA", "-30.00"))
    assert '<a href="/analytics?month=2026-01">Ir al último mes' in client.get("/analytics?month=2025-01").text


def test_many_categories_are_all_listed(client):
    names = ["MERCADONA", "BAR", "ALQUILER", "SEGURO", "TAXI", "FARMACIA", "ZARA", "CINE", "NETFLIX", "HOTEL"]
    load(client, *(("2026-01-02", name, f"-{100 - n}.00") for n, name in enumerate(names)))
    expenses, _ = charts(client)
    rows = listed(expenses)
    assert expenses.count("<path") == 8 and len(rows) == 11
    assert rows[7][:2] == (OTHER, "276,00\xa0€")
    assert [name for name, _, _ in rows[8:]] == ["Ocio", "Suscripciones", "Viajes"]
    assert expenses.count("<a ") == 10  # the group is not a category


def test_a_category_opens_the_dashboard(client):
    load(client, ("2026-01-02", "MERCADONA", "-60.00"), ("2026-01-02", "TAXI", "-20.00"))
    expenses, _ = charts(client)
    address = re.search(r'<a class="row" href="([^"]*)">(?:(?!</a>).)*Transporte', expenses.split("Comida</span>")[1], re.S)[1]
    address = address.replace("&amp;", "&")
    assert re.fullmatch(r"/dashboard\?month=2026-01&category=\d+#transactions", address)
    page = client.get(address).text
    assert "Categoría: <b>Transporte</b>" in page
    assert re.findall(r'<span class="description">(.*?)</span>', page) == ["TAXI"]


def test_the_month_is_kept_between_the_dashboard_and_the_charts(client):
    assert 'href="/analytics?month=2026-01"' in client.get("/dashboard?month=2026-01&show=review").text
    page = client.get("/analytics?month=2026-01").text
    assert 'href="/dashboard?month=2026-01"' in page
    assert '<a href="/analytics?month=2025-12" aria-label="Mes anterior"' in page
    assert '<a href="/analytics?month=2026-02" aria-label="Mes siguiente"' in page
    assert "Enero <span" in page
    assert client.get("/analytics?month=nope").status_code == 200


def test_names_are_never_run_as_html(client):
    client.post("/categories", data={"name": '"><b>x', "kind": "expense"})
    load(client, ("2026-01-02", "KIOSCO", "-60.00"))
    mine = re.search(r'<option value="(\d+)">&#34;', client.get("/categories").text)[1]
    client.post("/assign", data={"transaction_id": 1, "category_id": mine, "applies_to": "payment"})
    page = client.get("/analytics?month=2026-01").text
    assert "<b>x" not in page and "&lt;b&gt;x" in page
    assert "style=" not in page and "<script" not in page
