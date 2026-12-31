"""Fake transactions for the previous month and this one, up to today.

A month always produces the same payments, so loading the sample again another
day only adds the days that have passed since. Print it as a file with:
python -m finances.sample
"""

import csv
import io
from datetime import date, timedelta

from finances.importers import CSV_COLUMNS

ACCOUNT = "Cuenta de ejemplo"

# day, description, amount
MONTH = [
    (1, "NOMINA EMPRESA FICTICIA SL", "2150.00"),
    (1, "ALQUILER PISO", "-780.00"),
    (2, "COMPRA MERCADONA 1234", "-63.42"),
    (3, "CAFETERIA LA PLAZA", "-1.80"),
    (3, "CAFETERIA LA PLAZA", "-1.80"),  # two identical coffees: both are real
    (4, "NETFLIX.COM", "-13.99"),
    (5, "TRASPASO A CUENTA AHORRO", "-250.00"),
    (6, "RECIBO IBERDROLA", "-54.17"),
    (8, "LIDL 0456", "-38.05"),
    (9, "BIZUM ANA FICTICIA", "15.00"),
    (11, "FARMACIA CENTRAL", "-9.60"),
    (12, "TALLER EJEMPLO 01", "-45.00"),
    (14, "RESTAURANTE EL FAROL", "-32.50"),
    (16, "COMPRA MERCADONA 5678", "-71.88"),
    (18, "ZARA 0021", "-49.95"),
    (20, "DEVOLUCION ZARA 0021", "19.95"),
    (22, "RENFE VIAJEROS", "-27.30"),
    (24, "TALLER EJEMPLO 02", "-18.00"),
    (26, "CARREFOUR 099", "-55.21"),
]


def sample_csv(today: date) -> str:
    this_month = today.replace(day=1)
    last_month = (this_month - timedelta(days=1)).replace(day=1)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for month in (last_month, this_month):
        for number, (day, description, amount) in enumerate(MONTH, start=1):
            booked = month.replace(day=day)
            if booked <= today:
                reference = f"SAMPLE-{booked:%Y%m}-{number:02}"
                writer.writerow([booked, description, amount, "EUR", ACCOUNT, reference])
    return out.getvalue()


if __name__ == "__main__":
    print(sample_csv(date.today()), end="")
