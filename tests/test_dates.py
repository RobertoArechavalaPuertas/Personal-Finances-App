from datetime import date, datetime

from finances.dates import day_name, full_date, moment, month_name, month_title
from finances.money import money


def test_days_and_months_are_in_spanish():
    assert day_name("2026-01-07") == "Miércoles 7 ene"
    assert full_date("2026-09-30") == "30 sep 2026"
    assert month_name("2026-03-10") == "marzo de 2026" and month_title(date(2026, 12, 1)) == "Diciembre"


def test_moment():
    assert moment(datetime(2020, 1, 3, 1, 5)) == "el 3 ene a la 01:05"
    assert moment(datetime(2020, 1, 3, 13, 5)) == "el 3 ene a las 13:05"
    assert moment(datetime.now()).startswith("hoy a la")


def test_money_is_written_as_in_spain():
    assert [money(c) for c in (0, 5, -123456, 123456789)] == [
        "0,00\xa0€", "0,05\xa0€", "−1.234,56\xa0€", "1.234.567,89\xa0€",
    ]
